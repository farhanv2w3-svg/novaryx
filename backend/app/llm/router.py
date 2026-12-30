"""Central LiteLLM routing layer: model groups, explicit fallback chains, bounded retries,
provider health, rate-limit integration and strict free-only enforcement.

Agents call ``router.complete(...)`` only. No agent imports a provider SDK.
"""
from __future__ import annotations

import asyncio
import json
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

from pydantic import BaseModel, ValidationError

from ..config import get_settings
from ..rate_limit.manager import GROUPS, RateLimitManager, ReservationRejected, get_rate_limit_manager
from ..security import redact_text
from .errors import (
    InvalidKeyError,
    LLMError,
    MalformedOutputError,
    MissingKeyError,
    ModelUnavailableError,
    NoProviderAvailableError,
    RateLimitError,
    SSLCertError,
    TokenLimitError,
    TransientError,
    UnknownProviderError,
)
from .mock import mock_completion
from .providers import litellm_complete, missing_env


@dataclass
class LLMResult:
    content: str
    parsed: Any
    provider: str
    model: str
    model_group: str
    input_tokens: int
    output_tokens: int
    attempts: list[dict] = field(default_factory=list)


def parse_json_lenient(text: str) -> Any:
    """Parse JSON from an LLM response: tolerates code fences and leading/trailing prose."""
    if not isinstance(text, str) or not text.strip():
        raise ValueError("Empty response")
    cleaned = text.strip()
    if cleaned.startswith("```"):
        lines = cleaned.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip().startswith("```"):
            lines = lines[:-1]
        cleaned = "\n".join(lines).strip()
    try:
        return json.loads(cleaned)
    except Exception:
        pass
    start = cleaned.find("{")
    if start == -1:
        raise ValueError("No JSON object found in response")
    end = cleaned.rfind("}")
    if end > start:
        try:
            return json.loads(cleaned[start : end + 1])
        except Exception:
            pass
    try:
        obj, _ = json.JSONDecoder().raw_decode(cleaned[start:])
        return obj
    except Exception as exc:
        raise ValueError(f"Invalid JSON: {exc}") from exc


_REPAIR_INSTRUCTION = (
    "Your previous reply could not be accepted. Error: {error}. "
    "Return ONLY one valid JSON object that matches the requested schema. "
    "No markdown fences, no commentary."
)


class LLMRouter:
    def __init__(
        self,
        limiter: Optional[RateLimitManager] = None,
        *,
        sleep: Callable[[float], Any] = asyncio.sleep,
        call_provider: Callable[..., Any] = litellm_complete,
        max_transient_retries: int = 2,
        max_json_repairs: int = 1,
        transient_backoff: float = 0.25,
    ):
        self.limiter = limiter or get_rate_limit_manager()
        self._sleep = sleep
        self._call_provider = call_provider
        self.max_transient_retries = max_transient_retries
        self.max_json_repairs = max_json_repairs
        self.transient_backoff = transient_backoff

    async def complete(
        self,
        *,
        group: str,
        agent: str,
        messages: list[dict[str, str]],
        schema: Optional[type[BaseModel]] = None,
        mock_context: Optional[dict[str, Any]] = None,
        project_id: Optional[int] = None,
        run_id: Optional[str] = None,
        trace: Optional[Callable[[str, str, dict], None]] = None,
        max_tokens: int = 4096,
        temperature: float = 0.2,
        task: str = "json",
        free_only: Optional[bool] = None,
    ) -> LLMResult:
        if group not in GROUPS:
            raise ValueError(f"Unknown model group '{group}'")
        settings = get_settings()
        if free_only is None:
            free_only = settings.free_only_mode
        mock_mode = settings.mock_mode

        def emit(event_type: str, message: str, data: dict | None = None) -> None:
            if trace is not None:
                try:
                    trace(event_type, redact_text(message, 500), data or {})
                except Exception:
                    pass

        all_candidates = self.limiter.candidate_configs(group, free_only=False)
        candidates = []
        excluded: set[int] = set()
        chain_notes: list[str] = []
        for cand in all_candidates:
            if mock_mode and cand["provider"] != "mock":
                # Mock mode never calls real providers, even when API keys are configured.
                excluded.add(cand["id"])
                continue
            if cand["provider"] == "mock" and not mock_mode:
                excluded.add(cand["id"])
                continue
            if free_only and cand.get("paid"):
                excluded.add(cand["id"])
                chain_notes.append(f"{cand['provider']}/{cand['model']}: paid_blocked_free_only")
                continue
            if cand["provider"] != "mock":
                miss = missing_env(cand["provider"])
                if miss:
                    excluded.add(cand["id"])
                    chain_notes.append(f"{cand['provider']}/{cand['model']}: missing_key")
                    continue
            candidates.append(cand)

        if not candidates:
            reasons = chain_notes or ["no_provider_configured"]
            emit("provider_unavailable", f"No configured provider for group '{group}'", {"group": group, "reasons": reasons})
            raise NoProviderAvailableError(
                f"No eligible provider for group '{group}'. Set the provider API keys or enable LLM_MOCK_MODE=true.",
                reasons=reasons,
            )

        est_input = sum(len(str(m.get("content", ""))) for m in messages) // 4 + 64
        reserved_estimate = est_input + max_tokens
        request_id = uuid.uuid4().hex
        max_outer = len(candidates) + 2  # every config is visited at most once
        attempts_log: list[dict] = []
        last_errors: list[str] = []
        failed_attempts: list[dict] = []

        for _ in range(max_outer):
            try:
                reservation = self.limiter.reserve(
                    group,
                    reserved_estimate,
                    free_only=free_only,
                    exclude_ids=excluded,
                    request_id=request_id,
                    project_id=project_id,
                    agent=agent,
                )
            except ReservationRejected as exc:
                reasons = [f"{r.provider}/{r.model}: {r.reason}" for r in exc.reasons]
                emit("provider_unavailable", f"No eligible provider for group '{group}'", {"group": group, "reasons": reasons + chain_notes})
                raise NoProviderAvailableError(
                    f"No eligible provider for group '{group}': {exc}", reasons=reasons + chain_notes
                ) from exc

            cid = reservation.config_id
            provider = reservation.provider
            model = reservation.model
            if provider == "mock" and not mock_mode:
                self.limiter.reconcile(reservation.usage_id, "rejected", error_type="mock_disabled")
                excluded.add(cid)
                continue

            base_messages = list(messages)
            current_messages = list(messages)
            transient_count = 0
            repairs = 0
            total_in = 0
            total_out = 0
            decided = False  # True when this config must not be retried

            while True:
                started = time.monotonic()
                try:
                    if provider == "mock":
                        content = mock_completion(
                            agent=agent,
                            context=mock_context or {},
                            schema_name=schema.__name__ if schema is not None else None,
                            messages=current_messages,
                            repair=repairs > 0,
                        )
                        in_tok = sum(len(str(m.get("content", ""))) for m in current_messages) // 4 + 16
                        out_tok = max(1, len(content) // 4)
                    else:
                        resp = await self._call_provider(
                            provider=provider,
                            model=model,
                            messages=current_messages,
                            temperature=temperature,
                            max_tokens=max_tokens,
                            json_mode=(task == "json"),
                            timeout=float(settings.llm_timeout_seconds),
                        )
                        content = resp.content
                        in_tok = resp.input_tokens or (sum(len(str(m.get("content", ""))) for m in current_messages) // 4 + 16)
                        out_tok = resp.output_tokens or max(1, len(content) // 4)
                    total_in += in_tok
                    total_out += out_tok
                    latency_ms = int((time.monotonic() - started) * 1000)

                    parsed: Any = content
                    if task == "json":
                        try:
                            parsed = parse_json_lenient(content)
                            if schema is not None:
                                parsed = schema.model_validate(parsed)
                        except (ValueError, ValidationError) as exc:
                            err = redact_text(str(exc), 500)
                            if repairs < self.max_json_repairs:
                                repairs += 1
                                emit(
                                    "llm_malformed",
                                    f"Malformed output from {provider}/{model}; requesting one repair",
                                    {"group": group, "agent": agent, "provider": provider, "model": model},
                                )
                                current_messages = (
                                    list(base_messages)
                                    + [{"role": "assistant", "content": content[:4000]}, {"role": "user", "content": _REPAIR_INSTRUCTION.format(error=err)}]
                                )
                                continue
                            self.limiter.reconcile(
                                reservation.usage_id,
                                "malformed",
                                actual_input_tokens=total_in,
                                actual_output_tokens=total_out,
                                latency_ms=latency_ms,
                                error_type="malformed_output",
                            )
                            last_errors.append(f"{provider}/{model}: malformed_output")
                            emit("provider_error", f"Malformed output from {provider}/{model}", {"group": group, "agent": agent, "error_type": "malformed_output"})
                            excluded.add(cid)
                            decided = True
                            break

                    self.limiter.reconcile(
                        reservation.usage_id,
                        "success",
                        actual_input_tokens=total_in,
                        actual_output_tokens=total_out,
                        latency_ms=latency_ms,
                    )
                    self.limiter.mark_success(cid)
                    attempts_log.append({"provider": provider, "model": model, "status": "success", "repairs": repairs, "transient_retries": transient_count})
                    emit(
                        "llm_call",
                        f"{group} → {provider}/{model} succeeded",
                        {
                            "group": group,
                            "agent": agent,
                            "provider": provider,
                            "model": model,
                            "status": "success",
                            "input_tokens": total_in,
                            "output_tokens": total_out,
                            "latency_ms": latency_ms,
                            "repairs": repairs,
                            "retries": transient_count,
                            "run_id": run_id,
                        },
                    )
                    return LLMResult(
                        content=content,
                        parsed=parsed,
                        provider=provider,
                        model=model,
                        model_group=group,
                        input_tokens=total_in,
                        output_tokens=total_out,
                        attempts=attempts_log,
                    )

                except RateLimitError as exc:
                    delay = self.limiter.mark_rate_limited(reservation.usage_id, cid, retry_after=exc.retry_after, http_status=exc.http_status or 429)
                    detail = redact_text(str(exc), 200)
                    last_errors.append(f"{provider}/{model} [rate_limited HTTP {exc.http_status or 429}]: {detail}")
                    failed_attempts.append({"provider": provider, "model": model, "error_type": "rate_limited", "http_status": exc.http_status or 429, "detail": detail})
                    emit(
                        "rate_limit",
                        f"{provider}/{model} returned HTTP {exc.http_status or 429}; cooling down {delay:.1f}s and falling back",
                        {"group": group, "agent": agent, "provider": provider, "model": model, "http_status": exc.http_status or 429, "cooldown_seconds": round(delay, 2)},
                    )
                    excluded.add(cid)
                    decided = True
                    break
                except InvalidKeyError as exc:
                    detail = redact_text(str(exc), 200)
                    self.limiter.mark_invalid_key(reservation.usage_id, cid, detail, http_status=exc.http_status or 401)
                    last_errors.append(f"{provider}/{model} [invalid_key HTTP {exc.http_status or 401}]: {detail}")
                    failed_attempts.append({"provider": provider, "model": model, "error_type": "invalid_key", "http_status": exc.http_status or 401, "detail": detail})
                    emit(
                        "invalid_key",
                        f"{provider}/{model} rejected credentials (HTTP {exc.http_status or 401}); provider disabled for fallback",
                        {"group": group, "agent": agent, "provider": provider, "model": model, "http_status": exc.http_status or 401},
                    )
                    excluded.add(cid)
                    decided = True
                    break
                except MissingKeyError as exc:
                    detail = redact_text(str(exc), 200)
                    self.limiter.reconcile(reservation.usage_id, "rejected", error_type="missing_key")
                    self.limiter.mark_transient_failure(cid, detail, cooldown_seconds=3600)
                    last_errors.append(f"{provider}/{model} [missing_key]: {detail}")
                    failed_attempts.append({"provider": provider, "model": model, "error_type": "missing_key", "http_status": None, "detail": detail})
                    emit("provider_skipped", f"{provider}/{model} skipped: missing API key", {"group": group, "provider": provider})
                    excluded.add(cid)
                    decided = True
                    break
                except SSLCertError as exc:
                    detail = redact_text(str(exc), 200)
                    self.limiter.reconcile(reservation.usage_id, "failed", error_type="ssl_error", http_status=exc.http_status)
                    self.limiter.mark_transient_failure(cid, detail, cooldown_seconds=300)
                    last_errors.append(f"{provider}/{model} [ssl_error]: {detail}")
                    failed_attempts.append({"provider": provider, "model": model, "error_type": "ssl_error", "http_status": exc.http_status, "detail": detail})
                    emit("provider_error", f"SSL certificate verification failed for {provider}/{model}: {detail}", {"group": group, "provider": provider, "model": model, "error_type": "ssl_error"})
                    excluded.add(cid)
                    decided = True
                    break
                except ModelUnavailableError as exc:
                    detail = redact_text(str(exc), 200)
                    status_code = exc.http_status or 404
                    self.limiter.reconcile(reservation.usage_id, "failed", error_type="model_unavailable", http_status=status_code)
                    self.limiter.mark_transient_failure(cid, detail, cooldown_seconds=300)
                    last_errors.append(f"{provider}/{model} [model_unavailable HTTP {status_code}]: {detail}")
                    failed_attempts.append({"provider": provider, "model": model, "error_type": "model_unavailable", "http_status": status_code, "detail": detail})
                    emit("provider_error", f"Model {provider}/{model} unavailable (HTTP {status_code}); trying next provider", {"group": group, "provider": provider, "model": model, "error_type": "model_unavailable", "http_status": status_code})
                    excluded.add(cid)
                    decided = True
                    break
                except TokenLimitError as exc:
                    detail = redact_text(str(exc), 200)
                    status_code = exc.http_status or 400
                    self.limiter.reconcile(reservation.usage_id, "failed", error_type="token_limit", http_status=status_code)
                    last_errors.append(f"{provider}/{model} [token_limit HTTP {status_code}]: {detail}")
                    failed_attempts.append({"provider": provider, "model": model, "error_type": "token_limit", "http_status": status_code, "detail": detail})
                    emit("provider_error", f"Token limit error on {provider}/{model} (HTTP {status_code}); trying next provider", {"group": group, "provider": provider, "model": model, "error_type": "token_limit", "http_status": status_code})
                    excluded.add(cid)
                    decided = True
                    break
                except TransientError as exc:
                    err_type = exc.error_type
                    if transient_count < self.max_transient_retries:
                        transient_count += 1
                        backoff = self.transient_backoff * (2 ** (transient_count - 1))
                        emit(
                            "llm_retry",
                            f"{err_type} on {provider}/{model}; retry {transient_count}/{self.max_transient_retries}",
                            {"group": group, "provider": provider, "model": model, "error_type": err_type, "attempt": transient_count, "backoff_seconds": backoff},
                        )
                        try:
                            await self._sleep(backoff)
                        except Exception:
                            pass
                        continue
                    latency_ms = int((time.monotonic() - started) * 1000)
                    detail = redact_text(str(exc), 200)
                    self.limiter.reconcile(
                        reservation.usage_id,
                        "failed",
                        actual_input_tokens=total_in,
                        actual_output_tokens=total_out,
                        latency_ms=latency_ms,
                        error_type=err_type,
                        http_status=exc.http_status,
                    )
                    self.limiter.mark_transient_failure(cid, detail, cooldown_seconds=5.0)
                    status_tag = f" HTTP {exc.http_status}" if exc.http_status else ""
                    last_errors.append(f"{provider}/{model} [{err_type}{status_tag}]: {detail}")
                    failed_attempts.append({"provider": provider, "model": model, "error_type": err_type, "http_status": exc.http_status, "detail": detail})
                    emit("provider_error", f"{err_type} failures exhausted on {provider}/{model}; falling back", {"group": group, "provider": provider, "model": model, "error_type": err_type, "http_status": exc.http_status})
                    excluded.add(cid)
                    decided = True
                    break
                except UnknownProviderError as exc:
                    detail = redact_text(str(exc), 200)
                    self.limiter.reconcile(reservation.usage_id, "failed", error_type="unknown_error", http_status=exc.http_status)
                    self.limiter.mark_transient_failure(cid, detail, cooldown_seconds=5.0)
                    status_tag = f" HTTP {exc.http_status}" if exc.http_status else ""
                    last_errors.append(f"{provider}/{model} [unknown_error{status_tag}]: {detail}")
                    failed_attempts.append({"provider": provider, "model": model, "error_type": "unknown_error", "http_status": exc.http_status, "detail": detail})
                    emit("provider_error", f"Unknown error from {provider}/{model}: {detail}", {"group": group, "provider": provider, "model": model, "error_type": "unknown_error", "http_status": exc.http_status})
                    excluded.add(cid)
                    decided = True
                    break
                except LLMError as exc:
                    detail = redact_text(str(exc), 200)
                    self.limiter.reconcile(reservation.usage_id, "failed", error_type=exc.error_type, http_status=exc.http_status)
                    status_tag = f" HTTP {exc.http_status}" if exc.http_status else ""
                    last_errors.append(f"{provider}/{model} [{exc.error_type}{status_tag}]: {detail}")
                    failed_attempts.append({"provider": provider, "model": model, "error_type": exc.error_type, "http_status": exc.http_status, "detail": detail})
                    excluded.add(cid)
                    decided = True
                    break
                except Exception as exc:  # defensive: never leave a reservation dangling
                    detail = redact_text(f"{type(exc).__name__}: {exc}", 200)
                    self.limiter.reconcile(reservation.usage_id, "failed", error_type="internal_error")
                    last_errors.append(f"{provider}/{model} [internal_error]: {detail}")
                    failed_attempts.append({"provider": provider, "model": model, "error_type": "internal_error", "http_status": None, "detail": detail})
                    emit("provider_error", f"Unexpected provider error: {detail}", {"group": group, "provider": provider})
                    excluded.add(cid)
                    decided = True
                    break

            if not decided:
                excluded.add(cid)
            if all(c["id"] in excluded for c in candidates):
                break

        raise NoProviderAvailableError(
            f"All providers for group '{group}' failed, are cooling down or unavailable: {'; '.join(last_errors + chain_notes) or 'none'}",
            reasons=last_errors + chain_notes,
            attempts=failed_attempts,
        )


_router: Optional[LLMRouter] = None


def get_router() -> LLMRouter:
    global _router
    if _router is None:
        _router = LLMRouter()
    return _router


def reset_router() -> None:
    global _router
    _router = None
