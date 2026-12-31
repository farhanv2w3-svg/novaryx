"""Cold-start timeout and retry checks for AI calls.

Covers the free Render backend rule: the first AI call after start (or a long idle gap)
must use a timeout of at least 120 s, and a timeout or connection reset must be retried
at least once instead of failing the run at once.
"""
from __future__ import annotations

import asyncio
import sqlite3
import time

from conftest import configure_env, reset_app_state

from app.config import get_settings
from app.llm.errors import TransientError
from app.llm.providers import ProviderResponse, classify_exception
from app.llm.router import LLMRouter
from app.rate_limit.manager import RateLimitManager


class RecordingProvider:
    def __init__(self, handler):
        self.handler = handler
        self.timeouts: list[float] = []
        self.calls = 0

    async def __call__(self, *, provider, model, messages, temperature, max_tokens, json_mode, timeout):
        self.calls += 1
        self.timeouts.append(timeout)
        outcome = self.handler(self.calls)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


def setup(monkeypatch, tmp_path, **env):
    env.setdefault("GEMINI_API_KEY", "test-gemini")
    env.setdefault("GROQ_API_KEY", "test-groq")
    env.setdefault("OPENROUTER_API_KEY", "test-openrouter")
    env.setdefault("LLM_MOCK_MODE", "false")
    configure_env(monkeypatch, tmp_path, **env)
    reset_app_state()
    from app.db import run_migrations
    from app.seed import seed_providers

    run_migrations()
    seed_providers()
    conn = sqlite3.connect(str(get_settings().db_path), timeout=10)
    try:
        conn.execute("UPDATE provider_configurations SET enabled = CASE WHEN provider = 'gemini' THEN 1 ELSE 0 END")
        conn.commit()
    finally:
        conn.close()
    return RateLimitManager(jitter_fn=lambda: 0.5)


def make_router(limiter, fake, max_retries=1):
    async def fake_sleep(_seconds):
        return None

    return LLMRouter(
        limiter=limiter,
        sleep=fake_sleep,
        call_provider=fake,
        max_transient_retries=max_retries,
        transient_backoff=0.01,
    )


def call(router, trace=None):
    return asyncio.run(
        router.complete(
            group="orchestrator",
            agent="test",
            messages=[{"role": "user", "content": "Say something useful"}],
            trace=trace,
            max_tokens=50,
        )
    )


def test_default_llm_timeouts_are_at_least_120_seconds(monkeypatch, tmp_path):
    configure_env(monkeypatch, tmp_path)
    reset_app_state()
    settings = get_settings()
    assert settings.llm_timeout_seconds >= 120
    assert settings.llm_cold_start_timeout_seconds >= 120
    assert settings.llm_cold_start_idle_seconds >= 600


def test_first_call_after_start_or_idle_uses_cold_start_timeout(monkeypatch, tmp_path):
    limiter = setup(monkeypatch, tmp_path)
    fake = RecordingProvider(lambda n: ProviderResponse(content='{"ok": true}', input_tokens=3, output_tokens=3))
    router = make_router(limiter, fake)
    settings = get_settings()

    # First call after process start: cold-start timeout (>= 120 s).
    call(router)
    assert fake.timeouts[0] >= 120
    assert fake.timeouts[0] >= float(settings.llm_cold_start_timeout_seconds)
    # Second call right after a success: normal timeout, still >= 120 s.
    call(router)
    assert fake.timeouts[1] == float(settings.llm_timeout_seconds)
    assert fake.timeouts[1] >= 120
    # After a long idle gap the server may have slept again: cold-start timeout returns.
    router._last_success_at = time.monotonic() - float(settings.llm_cold_start_idle_seconds) - 1
    call(router)
    assert fake.timeouts[2] >= float(settings.llm_cold_start_timeout_seconds)


def test_timeout_is_retried_then_succeeds(monkeypatch, tmp_path):
    limiter = setup(monkeypatch, tmp_path)
    events: list[str] = []

    def handler(n):
        if n == 1:
            return TransientError("Request timed out", reason="408 timeout", http_status=408)
        return ProviderResponse(content='{"ok": true}', input_tokens=3, output_tokens=3)

    fake = RecordingProvider(handler)
    router = make_router(limiter, fake, max_retries=1)
    res = call(router, trace=lambda et, _msg, _data: events.append(et))
    assert res.provider == "gemini"
    assert fake.calls == 2, "one retry after a timeout"
    assert events.count("llm_retry") == 1
    assert events.count("provider_error") == 0


def test_timeout_and_connection_reset_are_classified_as_retryable_transient():
    for exc in (TimeoutError("timed out"), ConnectionResetError("connection reset by peer")):
        classified = classify_exception(exc)
        assert isinstance(classified, TransientError)
        assert getattr(classified, "retryable", True) is True
