"""Central rate-limit and quota manager.

Every provider call must first reserve capacity atomically. Reservations and usage
histories live in the application's SQLite database (WAL mode) and are protected by
``BEGIN IMMEDIATE`` transactions, which makes the limiter atomic across threads and
across multiple worker processes that share the same database file.

Quota values set to NULL are treated as UNKNOWN (never invented). Only configured
limits are enforced.
"""
from __future__ import annotations

import json
import random
import sqlite3
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Optional

from ..config import get_settings

TS_FMT = "%Y-%m-%d %H:%M:%S.%f"
STALE_RESERVATION_SECONDS = 300
GROUPS = ("orchestrator", "research", "architect", "critique")


def _fmt(dt: datetime) -> str:
    if dt.tzinfo is not None:
        dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt.strftime(TS_FMT)


def _parse_dt(value: Any) -> Optional[datetime]:
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        dt = value
        if dt.tzinfo is not None:
            dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
        return dt
    text = str(value).strip().replace("T", " ")
    # strip timezone offset if present
    for suffix in ("+00:00", "Z"):
        if text.endswith(suffix):
            text = text[: -len(suffix)]
    if "." in text:
        head, frac = text.split(".", 1)
        frac = (frac + "000000")[:6]
        text = f"{head}.{frac}"
    else:
        text = text + ".000000"
    try:
        return datetime.strptime(text, TS_FMT)
    except ValueError:
        try:
            return datetime.fromisoformat(str(value).replace("Z", "+00:00")).astimezone(timezone.utc).replace(tzinfo=None)
        except Exception:
            return None


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


@dataclass
class Reservation:
    usage_id: int
    request_id: str
    config_id: int
    provider: str
    model: str
    model_group: str
    reserved_tokens: int


@dataclass
class RejectionReason:
    config_id: int
    provider: str
    model: str
    reason: str


class ReservationRejected(Exception):
    def __init__(self, group: str, reasons: list[RejectionReason]):
        self.group = group
        self.reasons = reasons
        summary = ", ".join(f"{r.provider}/{r.model}: {r.reason}" for r in reasons) or "no provider configured"
        super().__init__(f"No eligible provider for group '{group}' ({summary})")

    @property
    def primary_reason(self) -> str:
        return self.reasons[0].reason if self.reasons else "no_provider"


def is_paid_config(row: dict[str, Any]) -> bool:
    if row["provider"] == "mock":
        return False
    if row.get("paid"):
        return True
    return bool((row.get("input_cost_per_million") or 0) > 0 or (row.get("output_cost_per_million") or 0) > 0)


class RateLimitManager:
    def __init__(self, db_path: Optional[str] = None, *, jitter_fn: Optional[Callable[[], float]] = None):
        self._db_path = db_path
        self._jitter_fn = jitter_fn or random.random

    @property
    def db_path(self) -> str:
        return self._db_path or str(get_settings().db_path)

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=30.0, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout=8000")
        return conn

    # -------------------------------------------------------------- reservation
    def reserve(
        self,
        model_group: str,
        estimated_tokens: int,
        *,
        free_only: Optional[bool] = None,
        exclude_ids: Optional[set[int]] = None,
        now: Optional[datetime] = None,
        request_id: Optional[str] = None,
        project_id: Optional[int] = None,
        agent: str = "",
    ) -> Reservation:
        if free_only is None:
            free_only = get_settings().free_only_mode
        now = now or utcnow()
        exclude_ids = exclude_ids or set()
        request_id = request_id or uuid.uuid4().hex
        estimated_tokens = max(0, int(estimated_tokens))
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            stale_cutoff = _fmt(now - timedelta(seconds=STALE_RESERVATION_SECONDS))
            conn.execute(
                "UPDATE api_usage_records SET status='failed', error_type='stale_reservation', completed_at=? "
                "WHERE status='reserved' AND created_at < ?",
                (_fmt(now), stale_cutoff),
            )
            rows = conn.execute(
                "SELECT * FROM provider_configurations WHERE enabled=1 ORDER BY priority ASC, id ASC"
            ).fetchall()
            reasons: list[RejectionReason] = []
            for raw in rows:
                row = dict(raw)
                cid = row["id"]
                groups = row.get("model_groups") or "[]"
                if isinstance(groups, str):
                    try:
                        groups = json.loads(groups)
                    except Exception:
                        groups = []
                if model_group not in groups:
                    continue
                if cid in exclude_ids:
                    continue
                provider, model = row["provider"], row["model"]
                if free_only and is_paid_config(row):
                    reasons.append(RejectionReason(cid, provider, model, "paid_blocked_free_only"))
                    continue
                if row["health_status"] == "invalid_key":
                    reasons.append(RejectionReason(cid, provider, model, "invalid_key"))
                    continue
                cooldown_until = _parse_dt(row.get("cooldown_until"))
                if cooldown_until and cooldown_until > now:
                    reasons.append(RejectionReason(cid, provider, model, "cooldown"))
                    continue

                minute_ago = _fmt(now - timedelta(seconds=60))
                day_start = _fmt(now.replace(hour=0, minute=0, second=0, microsecond=0))
                concurrency_cutoff = _fmt(now - timedelta(seconds=STALE_RESERVATION_SECONDS))

                # RPM
                rpm_used = conn.execute(
                    "SELECT COUNT(*) FROM api_usage_records WHERE provider_config_id=? AND created_at >= ? "
                    "AND status NOT IN ('rejected', 'cooldown_rejected')",
                    (cid, minute_ago),
                ).fetchone()[0]
                if row["rpm"] is not None and rpm_used + 1 > row["rpm"]:
                    reasons.append(RejectionReason(cid, provider, model, "rpm_exceeded"))
                    continue

                # RPD (UTC day)
                rpd_used = conn.execute(
                    "SELECT COUNT(*) FROM api_usage_records WHERE provider_config_id=? AND created_at >= ? "
                    "AND status NOT IN ('rejected', 'cooldown_rejected')",
                    (cid, day_start),
                ).fetchone()[0]
                if row["rpd"] is not None and rpd_used + 1 > row["rpd"]:
                    reasons.append(RejectionReason(cid, provider, model, "rpd_exceeded"))
                    continue

                # Concurrency
                concurrent = conn.execute(
                    "SELECT COUNT(*) FROM api_usage_records WHERE provider_config_id=? AND status='reserved' AND created_at >= ?",
                    (cid, concurrency_cutoff),
                ).fetchone()[0]
                if row["concurrency_limit"] is not None and concurrent + 1 > row["concurrency_limit"]:
                    reasons.append(RejectionReason(cid, provider, model, "concurrency_exceeded"))
                    continue

                # TPM: actual tokens of completed calls in last 60s + reserved tokens of in-flight calls
                row_tpm = conn.execute(
                    "SELECT "
                    "COALESCE(SUM(CASE WHEN status IN ('success','failed','rate_limited','invalid_key','malformed') "
                    "THEN actual_input_tokens + actual_output_tokens ELSE 0 END), 0) AS completed_tokens, "
                    "COALESCE(SUM(CASE WHEN status='reserved' AND created_at >= ? THEN reserved_tokens ELSE 0 END), 0) AS reserved_tokens "
                    "FROM api_usage_records WHERE provider_config_id=? AND created_at >= ?",
                    (concurrency_cutoff, cid, minute_ago),
                ).fetchone()
                tpm_used = (row_tpm["completed_tokens"] or 0) + (row_tpm["reserved_tokens"] or 0)
                if row["tpm"] is not None and tpm_used + estimated_tokens > row["tpm"]:
                    reasons.append(RejectionReason(cid, provider, model, "tpm_exceeded"))
                    continue

                # TPD
                row_tpd = conn.execute(
                    "SELECT "
                    "COALESCE(SUM(CASE WHEN status IN ('success','failed','rate_limited','invalid_key','malformed') "
                    "THEN actual_input_tokens + actual_output_tokens ELSE 0 END), 0) AS completed_tokens, "
                    "COALESCE(SUM(CASE WHEN status='reserved' AND created_at >= ? THEN reserved_tokens ELSE 0 END), 0) AS reserved_tokens "
                    "FROM api_usage_records WHERE provider_config_id=? AND created_at >= ?",
                    (concurrency_cutoff, cid, day_start),
                ).fetchone()
                tpd_used = (row_tpd["completed_tokens"] or 0) + (row_tpd["reserved_tokens"] or 0)
                if row["tpd"] is not None and tpd_used + estimated_tokens > row["tpd"]:
                    reasons.append(RejectionReason(cid, provider, model, "tpd_exceeded"))
                    continue

                cur = conn.execute(
                    "INSERT INTO api_usage_records (request_id, provider_config_id, provider, model, model_group, project_id, agent, "
                    "status, reserved_tokens, estimated_input_tokens, actual_input_tokens, actual_output_tokens, created_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, 'reserved', ?, ?, 0, 0, ?)",
                    (request_id, cid, provider, model, model_group, project_id, agent, estimated_tokens, estimated_tokens, _fmt(now)),
                )
                usage_id = cur.lastrowid
                conn.execute("COMMIT")
                return Reservation(usage_id, request_id, cid, provider, model, model_group, estimated_tokens)

            conn.execute("COMMIT")
            raise ReservationRejected(model_group, reasons)
        except ReservationRejected:
            raise
        except Exception:
            try:
                conn.execute("ROLLBACK")
            except Exception:
                pass
            raise
        finally:
            conn.close()

    # -------------------------------------------------------------- reconciliation
    def reconcile(
        self,
        usage_id: int,
        status: str,
        *,
        actual_input_tokens: int = 0,
        actual_output_tokens: int = 0,
        latency_ms: Optional[int] = None,
        error_type: Optional[str] = None,
        http_status: Optional[int] = None,
        provider_remaining: Optional[dict] = None,
        now: Optional[datetime] = None,
    ) -> None:
        now = now or utcnow()
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(
                "UPDATE api_usage_records SET status=?, actual_input_tokens=?, actual_output_tokens=?, latency_ms=?, "
                "error_type=?, http_status=?, provider_reported_remaining=?, completed_at=? WHERE id=?",
                (
                    status,
                    int(actual_input_tokens or 0),
                    int(actual_output_tokens or 0),
                    latency_ms,
                    error_type,
                    http_status,
                    json.dumps(provider_remaining) if provider_remaining is not None else None,
                    _fmt(now),
                    usage_id,
                ),
            )
            conn.execute("COMMIT")
        except Exception:
            try:
                conn.execute("ROLLBACK")
            except Exception:
                pass
            raise
        finally:
            conn.close()

    def mark_success(self, config_id: int, now: Optional[datetime] = None) -> None:
        now = now or utcnow()
        self._update_config(config_id, health_status="ok", cooldown_until=None, last_error=None, last_success_at=_fmt(now))

    def mark_transient_failure(self, config_id: int, error: str, *, cooldown_seconds: float = 2.0, now: Optional[datetime] = None) -> None:
        now = now or utcnow()
        self._update_config(
            config_id,
            health_status="degraded",
            cooldown_until=_fmt(now + timedelta(seconds=cooldown_seconds)),
            last_error=error[:500],
            last_error_at=_fmt(now),
        )

    def mark_rate_limited(
        self,
        usage_id: Optional[int],
        config_id: int,
        *,
        retry_after: Optional[float] = None,
        now: Optional[datetime] = None,
        http_status: int = 429,
    ) -> float:
        """Put a provider into cooldown after HTTP 429. Returns the cooldown in seconds."""
        now = now or utcnow()
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            if retry_after is not None and retry_after >= 0:
                delay = min(float(retry_after), 3600.0)
            else:
                since = _fmt(now - timedelta(minutes=15))
                recent = conn.execute(
                    "SELECT COUNT(*) FROM api_usage_records WHERE provider_config_id=? AND status='rate_limited' AND created_at >= ?",
                    (config_id, since),
                ).fetchone()[0]
                base = min(300.0, 2.0 * (2 ** min(recent, 7)))
                delay = base + self._jitter_fn() * base * 0.5
            if usage_id is not None:
                conn.execute(
                    "UPDATE api_usage_records SET status='rate_limited', error_type='rate_limited', http_status=?, completed_at=? WHERE id=?",
                    (http_status, _fmt(now), usage_id),
                )
            conn.execute(
                "UPDATE provider_configurations SET health_status='cooldown', cooldown_until=?, last_error=?, last_error_at=?, updated_at=? WHERE id=?",
                (_fmt(now + timedelta(seconds=delay)), "rate_limited (HTTP 429)", _fmt(now), _fmt(now), config_id),
            )
            conn.execute("COMMIT")
            return delay
        except Exception:
            try:
                conn.execute("ROLLBACK")
            except Exception:
                pass
            raise
        finally:
            conn.close()

    def mark_invalid_key(self, usage_id: Optional[int], config_id: int, error: str = "invalid API key", now: Optional[datetime] = None, http_status: int = 401) -> None:
        now = now or utcnow()
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            if usage_id is not None:
                conn.execute(
                    "UPDATE api_usage_records SET status='invalid_key', error_type='invalid_key', http_status=?, completed_at=? WHERE id=?",
                    (http_status, _fmt(now), usage_id),
                )
            conn.execute(
                "UPDATE provider_configurations SET health_status='invalid_key', cooldown_until=NULL, last_error=?, last_error_at=?, updated_at=? WHERE id=?",
                (error[:300], _fmt(now), _fmt(now), config_id),
            )
            conn.execute("COMMIT")
        except Exception:
            try:
                conn.execute("ROLLBACK")
            except Exception:
                pass
            raise
        finally:
            conn.close()

    def reject_reservation_attempt(self) -> None:
        """No-op hook kept for API symmetry; rejected attempts are never inserted."""
        return None

    def reset_health(self, config_id: int, now: Optional[datetime] = None) -> bool:
        now = now or utcnow()
        conn = self._connect()
        try:
            cur = conn.execute(
                "UPDATE provider_configurations SET health_status='ok', cooldown_until=NULL, last_error=NULL, updated_at=? WHERE id=?",
                (_fmt(now), config_id),
            )
            return cur.rowcount > 0
        finally:
            conn.close()

    def _update_config(self, config_id: int, **fields: Any) -> None:
        if not fields:
            return
        fields["updated_at"] = _fmt(utcnow())
        cols = ", ".join(f"{k}=?" for k in fields)
        conn = self._connect()
        try:
            conn.execute(f"UPDATE provider_configurations SET {cols} WHERE id=?", (*fields.values(), config_id))
        finally:
            conn.close()

    def candidate_configs(self, model_group: str, free_only: bool = True) -> list[dict[str, Any]]:
        """Ordered provider configurations that serve a model group (enabled only)."""
        conn = self._connect()
        try:
            rows = conn.execute("SELECT * FROM provider_configurations WHERE enabled=1").fetchall()
        finally:
            conn.close()
        out: list[dict[str, Any]] = []
        for raw in rows:
            row = dict(raw)
            groups = row.get("model_groups") or []
            if isinstance(groups, str):
                try:
                    groups = json.loads(groups)
                except Exception:
                    groups = []
            if model_group not in groups:
                continue
            if free_only and is_paid_config(row):
                continue
            gp = row.get("group_priority") or {}
            if isinstance(gp, str):
                try:
                    gp = json.loads(gp)
                except Exception:
                    gp = {}
            eff_priority = gp.get(model_group, row["priority"]) if isinstance(gp, dict) else row["priority"]
            out.append({"id": row["id"], "provider": row["provider"], "model": row["model"], "priority": eff_priority, "paid": is_paid_config(row)})
        out.sort(key=lambda c: (c["priority"], c["id"]))
        return out

    def get_config(self, config_id: int) -> Optional[dict[str, Any]]:
        conn = self._connect()
        try:
            row = conn.execute("SELECT * FROM provider_configurations WHERE id=?", (config_id,)).fetchone()
            return dict(row) if row else None
        finally:
            conn.close()

    # -------------------------------------------------------------- reporting
    def usage_snapshot(self, now: Optional[datetime] = None) -> list[dict[str, Any]]:
        now = now or utcnow()
        minute_ago = _fmt(now - timedelta(seconds=60))
        day_start = _fmt(now.replace(hour=0, minute=0, second=0, microsecond=0))
        stale_cutoff = _fmt(now - timedelta(seconds=STALE_RESERVATION_SECONDS))
        conn = self._connect()
        try:
            configs = [dict(r) for r in conn.execute("SELECT * FROM provider_configurations ORDER BY priority ASC, id ASC").fetchall()]
            out = []
            for cfg in configs:
                cid = cfg["id"]
                rpm_used = conn.execute(
                    "SELECT COUNT(*) FROM api_usage_records WHERE provider_config_id=? AND created_at >= ? "
                    "AND status NOT IN ('rejected','cooldown_rejected')",
                    (cid, minute_ago),
                ).fetchone()[0]
                rpd_used = conn.execute(
                    "SELECT COUNT(*) FROM api_usage_records WHERE provider_config_id=? AND created_at >= ? "
                    "AND status NOT IN ('rejected','cooldown_rejected')",
                    (cid, day_start),
                ).fetchone()[0]
                concurrent = conn.execute(
                    "SELECT COUNT(*) FROM api_usage_records WHERE provider_config_id=? AND status='reserved' AND created_at >= ?",
                    (cid, stale_cutoff),
                ).fetchone()[0]
                tpm_used = conn.execute(
                    "SELECT COALESCE(SUM(actual_input_tokens + actual_output_tokens),0) FROM api_usage_records "
                    "WHERE provider_config_id=? AND created_at >= ? AND status IN ('success','failed','rate_limited','invalid_key','malformed')",
                    (cid, minute_ago),
                ).fetchone()[0]
                q = conn.execute(
                    "SELECT COALESCE(SUM(CASE WHEN status IN ('success','failed','rate_limited','invalid_key','malformed') "
                    "THEN actual_input_tokens + actual_output_tokens ELSE 0 END),0) AS completed, "
                    "COALESCE(SUM(CASE WHEN status='reserved' AND created_at >= ? THEN reserved_tokens ELSE 0 END),0) AS inflight, "
                    "COALESCE(SUM(CASE WHEN status='success' THEN actual_input_tokens + actual_output_tokens ELSE 0 END),0) AS success_tokens "
                    "FROM api_usage_records WHERE provider_config_id=? AND created_at >= ?",
                    (stale_cutoff, cid, day_start),
                ).fetchone()
                tpd_used = (q["completed"] or 0) + (q["inflight"] or 0)
                remaining = {
                    "rpm": max(0, cfg["rpm"] - rpm_used) if cfg["rpm"] is not None else None,
                    "rpd": max(0, cfg["rpd"] - rpd_used) if cfg["rpd"] is not None else None,
                    "tpm": max(0, cfg["tpm"] - tpm_used) if cfg["tpm"] is not None else None,
                    "tpd": max(0, cfg["tpd"] - tpd_used) if cfg["tpd"] is not None else None,
                    "concurrency": max(0, cfg["concurrency_limit"] - concurrent) if cfg["concurrency_limit"] is not None else None,
                }
                cooldown_until = _parse_dt(cfg.get("cooldown_until"))
                cfg_public = {k: v for k, v in cfg.items()}
                for g in ("model_groups", "group_priority"):
                    if isinstance(cfg_public.get(g), str):
                        try:
                            cfg_public[g] = json.loads(cfg_public[g])
                        except Exception:
                            cfg_public[g] = []
                out.append(
                    {
                        "config": cfg_public,
                        "usage": {
                            "rpm_used": rpm_used,
                            "rpd_used": rpd_used,
                            "tpm_used": tpm_used,
                            "tpd_used": tpd_used,
                            "concurrent": concurrent,
                            "day_success_tokens": q["success_tokens"] or 0,
                        },
                        "remaining": remaining,
                        "cooldown_remaining_seconds": max(0, int((cooldown_until - now).total_seconds())) if cooldown_until and cooldown_until > now else 0,
                        "in_cooldown": bool(cooldown_until and cooldown_until > now),
                        "effective_paid": is_paid_config(cfg),
                    }
                )
            return out
        finally:
            conn.close()

    def recent_usage(self, limit: int = 50) -> list[dict[str, Any]]:
        conn = self._connect()
        try:
            rows = conn.execute(
                "SELECT id, request_id, provider, model, model_group, project_id, agent, status, reserved_tokens, "
                "actual_input_tokens, actual_output_tokens, latency_ms, error_type, http_status, created_at, completed_at "
                "FROM api_usage_records ORDER BY id DESC LIMIT ?",
                (max(1, min(limit, 500)),),
            ).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()


_manager: Optional[RateLimitManager] = None


def get_rate_limit_manager() -> RateLimitManager:
    global _manager
    if _manager is None:
        _manager = RateLimitManager()
    return _manager


def reset_rate_limit_manager() -> None:
    global _manager
    _manager = None
