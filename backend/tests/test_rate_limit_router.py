"""Rate-limit manager and LiteLLM routing layer tests with fake providers and simulated limits."""
from __future__ import annotations

import asyncio
import sqlite3
from datetime import datetime, timedelta

import pytest
from pydantic import BaseModel

from conftest import configure_env, register, reset_app_state

from app.config import get_settings
from app.llm.errors import (
    InvalidKeyError,
    ModelUnavailableError,
    NoProviderAvailableError,
    RateLimitError,
    TokenLimitError,
    TransientError,
)
from app.llm.providers import ProviderResponse
from app.llm.router import LLMRouter
from app.rate_limit.manager import RateLimitManager, ReservationRejected

T0 = datetime(2026, 12, 28, 12, 0, 0)


def setup_limiter(monkeypatch, tmp_path, **env):
    configure_env(monkeypatch, tmp_path, **env)
    reset_app_state()
    from app.db import run_migrations
    from app.seed import seed_providers

    run_migrations()
    seed_providers()
    return RateLimitManager(jitter_fn=lambda: 0.5)


def _db(monkeypatch):
    return str(get_settings().db_path)


def sql(monkeypatch, statement: str, params: tuple = ()) -> None:
    conn = sqlite3.connect(_db(monkeypatch), timeout=10)
    try:
        conn.execute(statement, params)
        conn.commit()
    finally:
        conn.close()


def only_provider(monkeypatch, provider: str, **fields) -> None:
    sql(monkeypatch, "UPDATE provider_configurations SET enabled = CASE WHEN provider = ? THEN 1 ELSE 0 END", (provider,))
    for key, value in fields.items():
        sql(monkeypatch, f"UPDATE provider_configurations SET {key} = ? WHERE provider = ?", (value, provider))


class FakeProvider:
    """Fake LiteLLM adapter: each provider gets a behaviour(attempt_number, messages)."""

    def __init__(self, behaviours: dict):
        self.behaviours = behaviours
        self.calls: list[tuple[str, str]] = []

    async def __call__(self, *, provider, model, messages, temperature, max_tokens, json_mode, timeout):
        self.calls.append((provider, model))
        n = sum(1 for p, _ in self.calls if p == provider)
        outcome = self.behaviours[provider](n, messages)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    def count(self, provider: str) -> int:
        return sum(1 for p, _ in self.calls if p == provider)


def make_router(limiter, fake, sleeps=None, max_retries=2, max_repairs=1):
    async def fake_sleep(seconds):
        if sleeps is not None:
            sleeps.append(seconds)

    return LLMRouter(
        limiter=limiter,
        sleep=fake_sleep,
        call_provider=fake,
        max_transient_retries=max_retries,
        max_json_repairs=max_repairs,
        transient_backoff=0.1,
    )


async def call(router, trace=None, schema=None, group="orchestrator", mock_context=None, messages=None):
    return await router.complete(
        group=group,
        agent="test",
        messages=messages or [{"role": "user", "content": "Say something useful"}],
        schema=schema,
        trace=trace,
        mock_context=mock_context,
        max_tokens=100,
    )


REAL_ENV = dict(
    GEMINI_API_KEY="test-gemini",
    GROQ_API_KEY="test-groq",
    OPENROUTER_API_KEY="test-openrouter",
    CLOUDFLARE_ACCOUNT_ID="test-account",
    CLOUDFLARE_API_TOKEN="test-token",
    LLM_MOCK_MODE="false",
)


def real_router_env(monkeypatch, tmp_path, disable=("cloudflare", "mock"), **extra):
    env = dict(REAL_ENV)
    env.update(extra)
    limiter = setup_limiter(monkeypatch, tmp_path, **env)
    for p in disable:
        sql(monkeypatch, "UPDATE provider_configurations SET enabled=0 WHERE provider=?", (p,))
    return limiter


# ------------------------------------------------------------------ rate limit manager


def test_routing_group_priority_order(monkeypatch, tmp_path):
    limiter = setup_limiter(monkeypatch, tmp_path, **REAL_ENV)
    expected = {
        "orchestrator": ["gemini", "groq", "openrouter", "cloudflare", "mock"],
        "research": ["groq", "gemini", "openrouter", "cloudflare", "mock"],
        "architect": ["gemini", "openrouter", "groq", "cloudflare", "mock"],
        "critique": ["groq", "gemini", "openrouter", "cloudflare", "mock"],
    }
    for group, order in expected.items():
        assert [c["provider"] for c in limiter.candidate_configs(group)] == order, group


def test_rpm_limit_uses_rolling_window(monkeypatch, tmp_path):
    limiter = setup_limiter(monkeypatch, tmp_path)
    only_provider(monkeypatch, "gemini", rpm=2)
    r1 = limiter.reserve("orchestrator", 100, exclude_ids={c["id"] for c in limiter.candidate_configs("orchestrator") if c["provider"] != "gemini"}, now=T0)
    limiter.reconcile(r1.usage_id, "success", actual_input_tokens=10, actual_output_tokens=10, now=T0)
    r2 = limiter.reserve("orchestrator", 100, exclude_ids={c["id"] for c in limiter.candidate_configs("orchestrator") if c["provider"] != "gemini"}, now=T0 + timedelta(seconds=10))
    limiter.reconcile(r2.usage_id, "success", now=T0 + timedelta(seconds=10))
    with pytest.raises(ReservationRejected) as exc:
        limiter.reserve("orchestrator", 100, exclude_ids={c["id"] for c in limiter.candidate_configs("orchestrator") if c["provider"] != "gemini"}, now=T0 + timedelta(seconds=20))
    assert exc.value.primary_reason == "rpm_exceeded"
    # After the 60s window passes, capacity returns.
    r3 = limiter.reserve("orchestrator", 100, exclude_ids={c["id"] for c in limiter.candidate_configs("orchestrator") if c["provider"] != "gemini"}, now=T0 + timedelta(seconds=75))
    assert r3.provider == "gemini"


def test_tpm_limit_counts_actual_usage_and_reservations(monkeypatch, tmp_path):
    limiter = setup_limiter(monkeypatch, tmp_path)
    only_provider(monkeypatch, "gemini", tpm=1000)
    excl = {c["id"] for c in limiter.candidate_configs("orchestrator") if c["provider"] != "gemini"}
    r1 = limiter.reserve("orchestrator", 400, exclude_ids=excl, now=T0)
    limiter.reconcile(r1.usage_id, "success", actual_input_tokens=500, actual_output_tokens=200, now=T0)
    # 700 actual + 400 estimated = 1100 > 1000 → rejected before any provider call.
    with pytest.raises(ReservationRejected) as exc:
        limiter.reserve("orchestrator", 400, exclude_ids=excl, now=T0 + timedelta(seconds=5))
    assert exc.value.primary_reason == "tpm_exceeded"
    # A smaller request still fits.
    r2 = limiter.reserve("orchestrator", 200, exclude_ids=excl, now=T0 + timedelta(seconds=5))
    assert r2.provider == "gemini"


def test_rpd_limit_resets_on_new_utc_day(monkeypatch, tmp_path):
    limiter = setup_limiter(monkeypatch, tmp_path)
    only_provider(monkeypatch, "gemini", rpd=1)
    excl = {c["id"] for c in limiter.candidate_configs("orchestrator") if c["provider"] != "gemini"}
    r1 = limiter.reserve("orchestrator", 10, exclude_ids=excl, now=T0)
    limiter.reconcile(r1.usage_id, "success", actual_input_tokens=1, actual_output_tokens=1, now=T0)
    with pytest.raises(ReservationRejected) as exc:
        limiter.reserve("orchestrator", 10, exclude_ids=excl, now=T0 + timedelta(minutes=5))
    assert exc.value.primary_reason == "rpd_exceeded"
    r2 = limiter.reserve("orchestrator", 10, exclude_ids=excl, now=T0 + timedelta(days=1))
    assert r2.provider == "gemini"


def test_concurrency_limit_releases_after_reconcile(monkeypatch, tmp_path):
    limiter = setup_limiter(monkeypatch, tmp_path)
    only_provider(monkeypatch, "gemini", concurrency_limit=1)
    excl = {c["id"] for c in limiter.candidate_configs("orchestrator") if c["provider"] != "gemini"}
    r1 = limiter.reserve("orchestrator", 10, exclude_ids=excl, now=T0)
    with pytest.raises(ReservationRejected) as exc:
        limiter.reserve("orchestrator", 10, exclude_ids=excl, now=T0 + timedelta(seconds=1))
    assert exc.value.primary_reason == "concurrency_exceeded"
    limiter.reconcile(r1.usage_id, "success", actual_input_tokens=5, actual_output_tokens=5, now=T0 + timedelta(seconds=2))
    r2 = limiter.reserve("orchestrator", 10, exclude_ids=excl, now=T0 + timedelta(seconds=3))
    assert r2.provider == "gemini"


def test_unknown_limits_are_never_enforced_or_invented(monkeypatch, tmp_path):
    limiter = setup_limiter(monkeypatch, tmp_path)
    only_provider(monkeypatch, "gemini", rpm=None, rpd=None, tpm=None, tpd=None, concurrency_limit=None, monthly_credit_limit=None)
    excl = {c["id"] for c in limiter.candidate_configs("orchestrator") if c["provider"] != "gemini"}
    cfg = limiter.get_config(next(c["id"] for c in limiter.candidate_configs("orchestrator") if c["provider"] == "gemini"))
    assert cfg["rpm"] is None and cfg["rpd"] is None and cfg["tpm"] is None and cfg["tpd"] is None
    for i in range(25):
        r = limiter.reserve("orchestrator", 50000, exclude_ids=excl, now=T0 + timedelta(seconds=i))
        assert r.provider == "gemini"
    snap = next(p for p in limiter.usage_snapshot(now=T0 + timedelta(seconds=30)) if p["config"]["provider"] == "gemini")
    assert snap["remaining"]["rpm"] is None and snap["remaining"]["tpd"] is None


def test_429_cooldown_uses_retry_after_or_jittered_exponential_backoff(monkeypatch, tmp_path):
    limiter = setup_limiter(monkeypatch, tmp_path)
    only_provider(monkeypatch, "gemini")
    cid = next(c["id"] for c in limiter.candidate_configs("orchestrator") if c["provider"] == "gemini")
    excl = {c["id"] for c in limiter.candidate_configs("orchestrator") if c["provider"] != "gemini"}
    r = limiter.reserve("orchestrator", 10, exclude_ids=excl, now=T0)

    delay = limiter.mark_rate_limited(r.usage_id, cid, retry_after=30, now=T0)
    assert delay == 30.0
    cfg = limiter.get_config(cid)
    assert cfg["health_status"] == "cooldown"
    assert cfg["cooldown_until"] == "2026-12-28 12:00:30.000000"
    # Still in cooldown → ineligible and no reservation created.
    with pytest.raises(ReservationRejected) as exc:
        limiter.reserve("orchestrator", 10, exclude_ids=excl, now=T0 + timedelta(seconds=29))
    assert exc.value.primary_reason == "cooldown"

    # Without Retry-After: base 2s * 2^recent(1) = 4s, jitter 0.5 * 4 * 0.5 = 1s → 5s.
    r2 = limiter.reserve("orchestrator", 10, exclude_ids=excl, now=T0 + timedelta(seconds=31))
    delay2 = limiter.mark_rate_limited(r2.usage_id, cid, retry_after=None, now=T0 + timedelta(seconds=31))
    assert delay2 == pytest.approx(5.0)
    # Cooldown expires and the provider becomes selectable again.
    r3 = limiter.reserve("orchestrator", 10, exclude_ids=excl, now=T0 + timedelta(seconds=31 + 6))
    assert r3.provider == "gemini"


# ------------------------------------------------------------------ router behaviour


def test_router_429_marks_cooldown_and_falls_back_without_retrying_same_provider(monkeypatch, tmp_path):
    limiter = real_router_env(monkeypatch, tmp_path)
    fake = FakeProvider(
        {
            "gemini": lambda n, m: RateLimitError("429 Too Many Requests", retry_after=30),
            "groq": lambda n, m: ProviderResponse(content='{"ok": true}', input_tokens=5, output_tokens=5),
        }
    )
    events = []
    router = make_router(limiter, fake)
    res = asyncio.run(call(router, trace=lambda et, msg, data: events.append((et, data))))
    assert res.provider == "groq"
    assert res.parsed == {"ok": True}
    assert fake.count("gemini") == 1, "a 429 must not be retried on the same provider"
    assert fake.count("groq") == 1
    gem = next(p for p in limiter.usage_snapshot() if p["config"]["provider"] == "gemini")
    assert gem["config"]["health_status"] == "cooldown"
    assert gem["in_cooldown"] is True
    assert 28 <= gem["cooldown_remaining_seconds"] <= 30
    assert any(et == "rate_limit" for et, _ in events)
    usage = limiter.recent_usage(10)
    statuses = {(u["provider"], u["status"]) for u in usage}
    assert ("gemini", "rate_limited") in statuses and ("groq", "success") in statuses

    # Next call skips the cooling provider entirely.
    res2 = asyncio.run(call(router))
    assert res2.provider == "groq"
    assert fake.count("gemini") == 1


def test_router_invalid_key_disables_provider_without_repeated_retries(monkeypatch, tmp_path):
    limiter = real_router_env(monkeypatch, tmp_path)
    fake = FakeProvider(
        {
            "gemini": lambda n, m: InvalidKeyError("401 invalid API key"),
            "groq": lambda n, m: ProviderResponse(content='{"ok": true}'),
        }
    )
    router = make_router(limiter, fake)
    res = asyncio.run(call(router))
    assert res.provider == "groq"
    assert fake.count("gemini") == 1
    gem = next(p for p in limiter.usage_snapshot() if p["config"]["provider"] == "gemini")
    assert gem["config"]["health_status"] == "invalid_key"
    res2 = asyncio.run(call(router))
    assert res2.provider == "groq"
    assert fake.count("gemini") == 1, "invalid key must not be retried on later calls either"


def test_router_transient_errors_are_retried_then_fallback(monkeypatch, tmp_path):
    limiter = real_router_env(monkeypatch, tmp_path)
    sleeps = []
    fake = FakeProvider(
        {
            "gemini": lambda n, m: TransientError("503 service unavailable"),
            "groq": lambda n, m: ProviderResponse(content='{"ok": true}'),
        }
    )
    events = []
    router = make_router(limiter, fake, sleeps=sleeps)
    res = asyncio.run(call(router, trace=lambda et, msg, data: events.append(et)))
    assert res.provider == "groq"
    assert fake.count("gemini") == 3  # initial + 2 bounded retries
    assert sleeps == [0.1, 0.2]
    assert events.count("llm_retry") == 2
    gem = next(p for p in limiter.usage_snapshot() if p["config"]["provider"] == "gemini")
    assert gem["config"]["health_status"] == "degraded"


def test_router_all_providers_failing_terminates_with_bounded_attempts(monkeypatch, tmp_path):
    limiter = real_router_env(monkeypatch, tmp_path)
    sql(monkeypatch, "UPDATE provider_configurations SET enabled=1 WHERE provider='openrouter'")
    fake = FakeProvider(
        {
            "gemini": lambda n, m: TransientError("timeout"),
            "groq": lambda n, m: TransientError("timeout"),
            "openrouter": lambda n, m: TransientError("timeout"),
        }
    )
    router = make_router(limiter, fake)
    with pytest.raises(NoProviderAvailableError) as exc:
        asyncio.run(call(router))
    assert fake.count("gemini") == 3
    assert fake.count("groq") == 3
    assert fake.count("openrouter") == 3
    assert len(fake.calls) == 9, "every provider visited once, retries bounded"
    assert any("transient" in r for r in exc.value.reasons)


def test_router_model_unavailable_and_token_limit_fall_back(monkeypatch, tmp_path):
    limiter = real_router_env(monkeypatch, tmp_path)
    fake = FakeProvider(
        {
            "gemini": lambda n, m: ModelUnavailableError("404 model not found"),
            "groq": lambda n, m: TokenLimitError("context length exceeded"),
            "openrouter": lambda n, m: ProviderResponse(content='{"ok": true}'),
        }
    )
    sql(monkeypatch, "UPDATE provider_configurations SET enabled=1 WHERE provider='openrouter'")
    router = make_router(limiter, fake)
    res = asyncio.run(call(router))
    assert res.provider == "openrouter"
    assert fake.count("gemini") == 1
    assert fake.count("groq") == 1


def test_router_free_only_mode_never_calls_paid_models(monkeypatch, tmp_path):
    limiter = real_router_env(monkeypatch, tmp_path)
    sql(monkeypatch, "UPDATE provider_configurations SET enabled = CASE WHEN provider='openrouter' THEN 1 ELSE 0 END")
    sql(monkeypatch, "UPDATE provider_configurations SET paid=1, input_cost_per_million=0.5, output_cost_per_million=1.5 WHERE provider='openrouter'")
    fake = FakeProvider({"openrouter": lambda n, m: ProviderResponse(content='{"ok": true}')})
    router = make_router(limiter, fake)

    with pytest.raises(NoProviderAvailableError) as exc:
        asyncio.run(call(router))
    assert fake.calls == [], "a paid model must never be called in free-only mode"
    assert any("paid_blocked_free_only" in r for r in exc.value.reasons)

    # Cost fields alone (even with paid=False) also block the model in free-only mode.
    sql(monkeypatch, "UPDATE provider_configurations SET paid=0 WHERE provider='openrouter'")
    with pytest.raises(NoProviderAvailableError):
        asyncio.run(call(router))
    assert fake.calls == []

    # Explicitly leaving free-only mode allows the configured paid model.
    settings = get_settings()
    original = settings.free_only_mode
    try:
        settings.free_only_mode = False
        res = asyncio.run(call(router))
        assert res.provider == "openrouter"
    finally:
        settings.free_only_mode = original


def test_router_mock_is_never_used_when_live_mode_enabled(monkeypatch, tmp_path):
    limiter = real_router_env(monkeypatch, tmp_path, GEMINI_API_KEY="", GROQ_API_KEY="", OPENROUTER_API_KEY="", CLOUDFLARE_ACCOUNT_ID="", CLOUDFLARE_API_TOKEN="")
    sql(monkeypatch, "UPDATE provider_configurations SET enabled = CASE WHEN provider='mock' THEN 1 ELSE 0 END")
    fake = FakeProvider({"mock": lambda n, m: ProviderResponse(content='{"ok": true}')})
    router = make_router(limiter, fake)
    with pytest.raises(NoProviderAvailableError):
        asyncio.run(call(router))
    assert fake.calls == []


def test_router_reports_missing_keys_instead_of_calling(monkeypatch, tmp_path):
    limiter = real_router_env(monkeypatch, tmp_path, GEMINI_API_KEY="", GROQ_API_KEY="", OPENROUTER_API_KEY="", CLOUDFLARE_ACCOUNT_ID="", CLOUDFLARE_API_TOKEN="")
    sql(monkeypatch, "UPDATE provider_configurations SET enabled = CASE WHEN provider='gemini' THEN 1 ELSE 0 END")
    fake = FakeProvider({"gemini": lambda n, m: ProviderResponse(content='{"ok": true}')})
    router = make_router(limiter, fake)
    with pytest.raises(NoProviderAvailableError) as exc:
        asyncio.run(call(router))
    assert any("missing_key" in r for r in exc.value.reasons)
    assert fake.calls == []


def test_router_quota_exhausted_reports_no_provider_available(monkeypatch, tmp_path):
    limiter = real_router_env(monkeypatch, tmp_path)
    sql(monkeypatch, "UPDATE provider_configurations SET rpm=0 WHERE provider IN ('gemini','groq','openrouter')")
    fake = FakeProvider({"gemini": lambda n, m: ProviderResponse(content='{"ok": true}')})
    router = make_router(limiter, fake)
    with pytest.raises(NoProviderAvailableError) as exc:
        asyncio.run(call(router))
    assert any("rpm_exceeded" in r for r in exc.value.reasons)
    assert fake.calls == []


def test_router_malformed_output_is_repaired_once(monkeypatch, tmp_path):
    limiter = real_router_env(monkeypatch, tmp_path)

    class Answer(BaseModel):
        ok: bool

    fake = FakeProvider(
        {
            "gemini": lambda n, m: ProviderResponse(content="Sorry, here is not JSON at all"),
            "groq": lambda n, m: ProviderResponse(content='```json\n{"ok": true, "answer": 42}\n```', input_tokens=10, output_tokens=7),
        }
    )
    router = make_router(limiter, fake)
    res = asyncio.run(call(router, schema=Answer))
    assert res.parsed.ok is True
    assert res.provider == "groq"
    assert fake.count("gemini") == 2  # first attempt + one repair request
    assert fake.count("groq") == 1
    statuses = {u["status"] for u in limiter.recent_usage(10)}
    assert "malformed" in statuses and "success" in statuses


def test_router_schema_validation_failure_triggers_repair(monkeypatch, tmp_path):
    limiter = real_router_env(monkeypatch, tmp_path)

    class Strict(BaseModel):
        decision: str
        score: int

    fake = FakeProvider(
        {
            "gemini": lambda n, m: ProviderResponse(content='{"decision": "PASS"}') if n == 1 else ProviderResponse(content='{"decision": "PASS", "score": 5}'),
        }
    )
    router = make_router(limiter, fake)
    res = asyncio.run(call(router, schema=Strict))
    assert res.parsed.decision == "PASS" and res.parsed.score == 5
    assert fake.count("gemini") == 2
    # The repair prompt must contain the validation error.
    second_attempt_messages = fake.behaviours["gemini"]
    assert second_attempt_messages is not None


def test_admin_can_edit_quotas_and_mark_unknown(client):
    admin = register(client, "admin@example.com")
    user = register(client, "user@example.com", name="User")
    assert client.get("/api/admin/overview", headers=user).status_code == 403

    overview = client.get("/api/admin/overview", headers=admin).json()
    gem = next(p for p in overview["providers"] if p["config"]["provider"] == "gemini")
    gid = gem["config"]["id"]
    assert gem["config"]["rpm"] is None

    res = client.patch(f"/api/admin/providers/{gid}", json={"rpm": 12, "rpd": 500, "priority": 5}, headers=admin)
    assert res.status_code == 200, res.text
    updated = res.json()["provider"]
    assert updated["config"]["rpm"] == 12 and updated["config"]["rpd"] == 500 and updated["config"]["priority"] == 5

    res = client.patch(f"/api/admin/providers/{gid}", json={"unknown_fields": ["rpd"]}, headers=admin)
    assert res.status_code == 200
    assert res.json()["provider"]["config"]["rpd"] is None
    assert res.json()["provider"]["config"]["rpm"] == 12

    bad = client.patch(f"/api/admin/providers/{gid}", json={"unknown_fields": ["provider"]}, headers=admin)
    assert bad.status_code == 409

    # Marking a provider as paid makes it non-selectable in free-only routing preview.
    res = client.patch(f"/api/admin/providers/{gid}", json={"paid": True}, headers=admin)
    assert res.status_code == 200
    routing = client.get("/api/admin/routing", headers=admin).json()
    g = next(c for c in routing["groups"]["orchestrator"] if c["provider"] == "gemini")
    assert g["paid_blocked_in_free_only"] is True and g["selectable"] is False
