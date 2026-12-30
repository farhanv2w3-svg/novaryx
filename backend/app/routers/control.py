"""API Control Centre routes (admin only): provider configs, quotas, routing, usage."""
from __future__ import annotations

import os
from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..config import get_settings
from ..db import get_db
from ..deps import require_admin
from ..errors import ConflictError, NotFoundError
from ..models import ProviderConfiguration, User
from ..rate_limit.manager import GROUPS, get_rate_limit_manager, is_paid_config
from ..schemas import ProviderUpdateRequest
from ..security import redact_text
from ..llm.providers import PROVIDER_ENV, missing_env

router = APIRouter(prefix="/api/admin", tags=["admin"])

QUOTA_FIELDS = ("rpm", "rpd", "tpm", "tpd", "concurrency_limit", "input_cost_per_million", "output_cost_per_million", "monthly_credit_limit")

KEY_GROUPS = {
    "Brain (LLM providers)": ["GEMINI_API_KEY", "GROQ_API_KEY", "OPENROUTER_API_KEY", "CLOUDFLARE_ACCOUNT_ID", "CLOUDFLARE_API_TOKEN"],
    "Eyes (web research)": ["TAVILY_API_KEY", "EXA_API_KEY", "JINA_API_KEY", "FIRECRAWL_API_KEY"],
    "Optional LLM providers": ["COHERE_API_KEY", "NVIDIA_NIM_API_KEY"],
}


def _key_status() -> list[dict[str, Any]]:
    out = []
    for group, names in KEY_GROUPS.items():
        for name in names:
            out.append({"group": group, "name": name, "configured": bool(os.environ.get(name, "").strip())})
    return out


def _routing_map(db: Session) -> dict[str, list[dict[str, Any]]]:
    settings = get_settings()
    limiter = get_rate_limit_manager()
    rows = list(db.scalars(select(ProviderConfiguration).order_by(ProviderConfiguration.priority, ProviderConfiguration.id)))
    result: dict[str, list[dict[str, Any]]] = {g: [] for g in GROUPS}
    for row in rows:
        gp = row.group_priority or {}
        for group in GROUPS:
            if group not in (row.model_groups or []):
                continue
            paid = is_paid_config({"provider": row.provider, "paid": row.paid, "input_cost_per_million": row.input_cost_per_million, "output_cost_per_million": row.output_cost_per_million})
            missing = missing_env(row.provider)
            active = (
                row.enabled
                and row.health_status != "invalid_key"
                and not (settings.free_only_mode and paid)
                and not (row.provider == "mock" and not settings.mock_mode)
            )
            result[group].append(
                {
                    "id": row.id,
                    "provider": row.provider,
                    "model": row.model,
                    "display_name": row.display_name,
                    "priority": gp.get(group, row.priority) if isinstance(gp, dict) else row.priority,
                    "enabled": row.enabled,
                    "health_status": row.health_status,
                    "paid": paid,
                    "paid_blocked_in_free_only": bool(settings.free_only_mode and paid),
                    "missing_env": missing,
                    "mock_disabled": row.provider == "mock" and not settings.mock_mode,
                    "selectable": bool(active and not missing),
                }
            )
    for g in GROUPS:
        result[g].sort(key=lambda c: (c["priority"], c["id"]))
    return result


@router.get("/overview")
def overview(db: Session = Depends(get_db), _admin: User = Depends(require_admin)):
    settings = get_settings()
    limiter = get_rate_limit_manager()
    return {
        "system": {
            "mock_mode": settings.mock_mode,
            "free_only_mode": settings.free_only_mode,
            "max_revisions": settings.max_revisions,
            "user_rate_limit_per_min": settings.user_rate_limit_per_min,
            "auth_rate_limit_per_min": settings.auth_rate_limit_per_min,
            "mock_research_when_no_key": settings.mock_research_when_no_key,
        },
        "providers": limiter.usage_snapshot(),
        "recent_usage": limiter.recent_usage(60),
        "env_keys": _key_status(),
        "routing": _routing_map(db),
    }


@router.get("/routing")
def routing(db: Session = Depends(get_db), _admin: User = Depends(require_admin)):
    return {"groups": _routing_map(db), "free_only_mode": get_settings().free_only_mode, "mock_mode": get_settings().mock_mode}


@router.get("/usage")
def usage(limit: int = Query(default=100, ge=1, le=500), _admin: User = Depends(require_admin)):
    return {"usage": get_rate_limit_manager().recent_usage(limit)}


@router.patch("/providers/{config_id}")
def update_provider(config_id: int, payload: ProviderUpdateRequest, db: Session = Depends(get_db), _admin: User = Depends(require_admin)):
    row = db.get(ProviderConfiguration, config_id)
    if row is None:
        raise NotFoundError("Provider configuration not found")
    data = payload.model_dump(exclude_unset=True)
    unknown = set(payload.unknown_fields or [])
    bad = unknown - set(QUOTA_FIELDS)
    if bad:
        raise ConflictError(f"Fields cannot be marked unknown: {', '.join(sorted(bad))}")

    simple_fields = ("display_name", "model", "priority", "enabled", "paid", "rpm", "rpd", "tpm", "tpd", "concurrency_limit", "input_cost_per_million", "output_cost_per_million", "monthly_credit_limit")
    for field in simple_fields:
        if field in data and data[field] is not None:
            setattr(row, field, data[field])
    for field in unknown:
        setattr(row, field, None)
    if "model_groups" in data and data["model_groups"] is not None:
        row.model_groups = [g for g in data["model_groups"] if g in GROUPS]
    if "group_priority" in data and data["group_priority"] is not None:
        row.group_priority = {k: int(v) for k, v in data["group_priority"].items() if k in GROUPS and isinstance(v, int) and 0 <= v <= 1000}
    if row.model_groups and not isinstance(row.model_groups, list):
        row.model_groups = []
    # A model must belong to at least one group to be routable; allow empty to disable routing but keep enabled flag explicit.
    if row.provider == "mock":
        row.paid = False
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise ConflictError("Another provider configuration already uses that provider and model name") from exc
    db.refresh(row)
    snap = next((p for p in get_rate_limit_manager().usage_snapshot() if p["config"]["id"] == row.id), None)
    return {"provider": snap}


@router.post("/providers/{config_id}/reset-health")
def reset_health(config_id: int, db: Session = Depends(get_db), _admin: User = Depends(require_admin)):
    row = db.get(ProviderConfiguration, config_id)
    if row is None:
        raise NotFoundError("Provider configuration not found")
    limiter = get_rate_limit_manager()
    limiter.reset_health(config_id)
    db.expire_all()
    snap = next((p for p in limiter.usage_snapshot() if p["config"]["id"] == config_id), None)
    return {"provider": snap}


@router.post("/providers/{config_id}/validate")
def validate_provider(config_id: int, db: Session = Depends(get_db), _admin: User = Depends(require_admin)):
    """Report whether a provider is configured without exposing key values or making paid calls."""
    row = db.get(ProviderConfiguration, config_id)
    if row is None:
        raise NotFoundError("Provider configuration not found")
    settings = get_settings()
    missing = missing_env(row.provider)
    return {
        "id": row.id,
        "provider": row.provider,
        "model": row.model,
        "missing_env": missing,
        "configured": not missing,
        "mock_mode": settings.mock_mode,
        "note": "No live call is made here. Disable LLM_MOCK_MODE and generate a project to verify connectivity."
        if not missing
        else "Set the missing environment variables and restart the server.",
    }
