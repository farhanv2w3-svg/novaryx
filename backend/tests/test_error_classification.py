"""Comprehensive error classification, router propagation, and API error-detail tests."""
from __future__ import annotations

import asyncio
import socket
import ssl
from types import SimpleNamespace

import pytest

from conftest import register
from test_rate_limit_router import FakeProvider, call, make_router, real_router_env, sql

from app.llm.errors import (
    InvalidKeyError,
    ModelUnavailableError,
    NetworkError,
    NoProviderAvailableError,
    ProviderUnavailableError,
    RateLimitError,
    RequestTimeoutError,
    SSLCertError,
    TokenLimitError,
    UnknownProviderError,
)
from app.llm.providers import ProviderResponse, classify_exception


class FakeVendorError(Exception):
    def __init__(self, msg: str, status_code: int | None = None):
        super().__init__(msg)
        self.status_code = status_code


def test_classify_all_http_and_transport_errors():
    assert isinstance(classify_exception(FakeVendorError("bad request", 400)), ModelUnavailableError)
    assert classify_exception(FakeVendorError("bad request", 400)).http_status == 400

    e401 = classify_exception(FakeVendorError("unauthorized", 401))
    assert isinstance(e401, InvalidKeyError) and e401.http_status == 401

    e403 = classify_exception(FakeVendorError("forbidden", 403))
    assert isinstance(e403, InvalidKeyError) and e403.http_status == 403

    e404 = classify_exception(FakeVendorError("not found", 404))
    assert isinstance(e404, ModelUnavailableError) and e404.http_status == 404

    e408 = classify_exception(FakeVendorError("request timeout", 408))
    assert isinstance(e408, RequestTimeoutError) and e408.http_status == 408

    e429 = classify_exception(FakeVendorError("rate limit exceeded", 429))
    assert isinstance(e429, RateLimitError) and e429.http_status == 429

    for code in (500, 502, 503):
        ex = classify_exception(FakeVendorError("upstream error", code))
        assert isinstance(ex, ProviderUnavailableError)
        assert ex.http_status == code

    assert isinstance(classify_exception(ConnectionError("connection reset")), NetworkError)
    assert isinstance(classify_exception(socket.gaierror("getaddrinfo failed")), NetworkError)
    assert isinstance(classify_exception(TimeoutError("timed out")), RequestTimeoutError)

    # SSL errors must be classified as SSLCertError even when wrapped in a 500 InternalServerError
    ssl_exc = ssl.SSLCertVerificationError("certificate verify failed: self-signed certificate in certificate chain")
    assert isinstance(classify_exception(ssl_exc), SSLCertError)
    wrapped = FakeVendorError("InternalServerError: Cannot connect to host api.groq.com:443 [SSL: CERTIFICATE_VERIFY_FAILED]", 500)
    wrapped.__cause__ = ssl_exc
    assert isinstance(classify_exception(wrapped), SSLCertError)

    # Context / token limit
    assert isinstance(classify_exception(FakeVendorError("maximum context length exceeded", 400)), TokenLimitError)

    # Unknown provider exception must NOT be classified as transient
    unk = classify_exception(RuntimeError("unexpected vendor payload failure"))
    assert isinstance(unk, UnknownProviderError)
    assert unk.error_type == "unknown_error"


def test_router_does_not_retry_ssl_or_unknown_errors_and_preserves_details(monkeypatch, tmp_path):
    limiter = real_router_env(monkeypatch, tmp_path)
    sql(monkeypatch, "UPDATE provider_configurations SET enabled=1 WHERE provider='openrouter'")
    fake = FakeProvider(
        {
            "gemini": lambda n, m: SSLCertError("SSL: CERTIFICATE_VERIFY_FAILED"),
            "groq": lambda n, m: UnknownProviderError("weird vendor error", http_status=418),
            "openrouter": lambda n, m: ProviderResponse(content='{"ok": true}'),
        }
    )
    router = make_router(limiter, fake)
    res = asyncio.run(call(router))
    assert res.provider == "openrouter"
    assert fake.count("gemini") == 1, "SSL error must not be retried"
    assert fake.count("groq") == 1, "Unknown error must not be retried as transient"


def test_router_failure_preserves_http_status_and_error_types(monkeypatch, tmp_path):
    limiter = real_router_env(monkeypatch, tmp_path)
    sql(monkeypatch, "UPDATE provider_configurations SET enabled=1 WHERE provider='openrouter'")
    fake = FakeProvider(
        {
            "gemini": lambda n, m: InvalidKeyError("401 invalid key", http_status=401),
            "groq": lambda n, m: ModelUnavailableError("404 model not found", http_status=404),
            "openrouter": lambda n, m: UnknownProviderError("unexpected failure", http_status=520),
        }
    )
    router = make_router(limiter, fake)
    with pytest.raises(NoProviderAvailableError) as exc:
        asyncio.run(call(router))
    attempts = exc.value.attempts
    assert len(attempts) == 3
    by_p = {a["provider"]: a for a in attempts}
    assert by_p["gemini"]["error_type"] == "invalid_key" and by_p["gemini"]["http_status"] == 401
    assert by_p["groq"]["error_type"] == "model_unavailable" and by_p["groq"]["http_status"] == 404
    assert by_p["openrouter"]["error_type"] == "unknown_error" and by_p["openrouter"]["http_status"] == 520


def test_api_endpoint_returns_structured_error_details(client, monkeypatch):
    headers = register(client, "errtest@example.com")
    # Force live mode with fake failing router
    from app.config import get_settings
    from app.llm import router as router_mod

    s = get_settings()
    orig_mock = s.mock_mode
    s.mock_mode = False
    fake_secret = "sk-" + "secret-value-1234567890"
    monkeypatch.setenv("GEMINI_API_KEY", fake_secret)
    try:
        async def fail_complete(**kwargs):
            raise NoProviderAvailableError(
                "All providers failed",
                reasons=["gemini/gemini-3.5-flash-lite [invalid_key HTTP 401]: Unauthorized"],
                attempts=[{"provider": "gemini", "model": "gemini-3.5-flash-lite", "error_type": "invalid_key", "http_status": 401, "detail": "Unauthorized"}],
            )

        monkeypatch.setattr(router_mod.get_router(), "complete", fail_complete)
        res = client.post("/api/projects", json={"prompt": "Build a test application for students", "project_type": "idea"}, headers=headers)
        assert res.status_code == 503
        body = res.json()
        assert body["error"]["code"] == "orchestrator_unavailable"
        assert "attempts" in body["error"]["details"]
        assert body["error"]["details"]["attempts"][0]["http_status"] == 401
        assert fake_secret not in res.text
    finally:
        s.mock_mode = orig_mock
