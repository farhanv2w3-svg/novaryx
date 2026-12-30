"""NOVARYX Local Environment & API Connectivity Diagnostic Tool.

Tests DNS, HTTPS/TLS, environment configuration, database provider state,
and real minimal API calls for all configured LLM and research providers.
All secrets are redacted.
"""
from __future__ import annotations

import asyncio
import json
import os
import socket
import ssl
import sys
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx

ROOT_DIR = Path(__file__).resolve().parent
BACKEND_DIR = ROOT_DIR / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.config import get_settings, reload_settings  # noqa: E402
from app.llm.providers import litellm_complete, missing_env  # noqa: E402
from app.security import redact_text  # noqa: E402


LLM_TARGETS = [
    ("gemini", "gemini-3.5-flash-lite", "https://generativelanguage.googleapis.com"),
    ("groq", "openai/gpt-oss-120b", "https://api.groq.com"),
    ("openrouter", "nvidia/nemotron-3.5-lightning:free", "https://openrouter.ai"),
    ("cloudflare", "@cf/meta/llama-3.1-8b-instruct", "https://api.cloudflare.com"),
]


def _proxy_env() -> dict[str, str]:
    keys = ["HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY", "http_proxy", "https_proxy", "all_proxy", "no_proxy", "SSL_CERT_FILE", "REQUESTS_CA_BUNDLE"]
    return {k: os.environ[k] for k in keys if os.environ.get(k)}


def check_dns_and_tls(url: str) -> dict[str, Any]:
    host = urlparse(url).hostname or ""
    out: dict[str, Any] = {"host": host, "dns": None, "tls": None}
    try:
        ips = sorted({info[4][0] for info in socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)})
        out["dns"] = f"ok ({len(ips)} IPs: {ips[0]})"
    except Exception as exc:
        out["dns"] = f"FAIL: {type(exc).__name__}: {exc}"
        return out

    try:
        ctx = ssl.create_default_context()
        with socket.create_connection((host, 443), timeout=10) as sock:
            with ctx.wrap_socket(sock, server_hostname=host) as ssock:
                out["tls"] = f"ok ({ssock.version()})"
    except Exception as exc:
        out["tls"] = f"FAIL: {type(exc).__name__}: {exc}"
    return out


async def test_llm_provider(provider: str, model: str, base_url: str) -> dict[str, Any]:
    net = await asyncio.to_thread(check_dns_and_tls, base_url)
    miss = missing_env(provider)
    if miss:
        return {
            "provider": provider,
            "model": model,
            "env": f"MISSING ({', '.join(miss)})",
            "network": net,
            "status": "SKIPPED_MISSING_KEY",
            "http_status": None,
            "detail": f"Missing env vars: {', '.join(miss)}",
        }
    t0 = time.monotonic()
    try:
        resp = await litellm_complete(
            provider=provider,
            model=model,
            messages=[{"role": "user", "content": 'Reply with valid JSON: {"ok": true}'}],
            temperature=0.1,
            max_tokens=1024,
            json_mode=True,
            timeout=25.0,
        )
        return {
            "provider": provider,
            "model": model,
            "env": "SET",
            "network": net,
            "status": "OK",
            "http_status": 200,
            "latency_s": round(time.monotonic() - t0, 2),
            "detail": redact_text(resp.content[:120], 120),
        }
    except Exception as exc:
        cause = exc.__cause__ or exc
        http_status = getattr(cause, "status_code", None) or getattr(cause, "http_status", None)
        if not isinstance(http_status, int):
            r = getattr(cause, "response", None)
            http_status = getattr(r, "status_code", None) if r is not None else None
        return {
            "provider": provider,
            "model": model,
            "env": "SET",
            "network": net,
            "status": f"FAIL ({type(exc).__name__})",
            "http_status": http_status,
            "latency_s": round(time.monotonic() - t0, 2),
            "detail": redact_text(str(exc), 400),
        }


async def test_tavily() -> dict[str, Any]:
    key = os.environ.get("TAVILY_API_KEY", "").strip()
    net = await asyncio.to_thread(check_dns_and_tls, "https://api.tavily.com")
    if not key:
        return {"provider": "tavily", "env": "MISSING", "network": net, "status": "SKIPPED_MISSING_KEY"}
    t0 = time.monotonic()
    try:
        async with httpx.AsyncClient(timeout=20.0) as client:
            r = await client.post(
                "https://api.tavily.com/search",
                headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
                json={"query": "python fastapi", "max_results": 1, "search_depth": "basic"},
            )
            return {
                "provider": "tavily",
                "env": "SET",
                "network": net,
                "status": "OK" if r.status_code == 200 else "FAIL",
                "http_status": r.status_code,
                "latency_s": round(time.monotonic() - t0, 2),
                "detail": f"results={len(r.json().get('results', []))}" if r.status_code == 200 else redact_text(r.text, 300),
            }
    except Exception as exc:
        return {"provider": "tavily", "env": "SET", "network": net, "status": f"FAIL ({type(exc).__name__})", "detail": redact_text(str(exc), 300)}


async def test_exa() -> dict[str, Any]:
    key = os.environ.get("EXA_API_KEY", "").strip()
    net = await asyncio.to_thread(check_dns_and_tls, "https://api.exa.ai")
    if not key:
        return {"provider": "exa", "env": "MISSING", "network": net, "status": "SKIPPED_MISSING_KEY"}
    t0 = time.monotonic()
    try:
        async with httpx.AsyncClient(timeout=20.0) as client:
            r = await client.post(
                "https://api.exa.ai/search",
                headers={"x-api-key": key, "Content-Type": "application/json"},
                json={"query": "python fastapi", "numResults": 1},
            )
            return {
                "provider": "exa",
                "env": "SET",
                "network": net,
                "status": "OK" if r.status_code == 200 else "FAIL",
                "http_status": r.status_code,
                "latency_s": round(time.monotonic() - t0, 2),
                "detail": redact_text(r.text, 200),
            }
    except Exception as exc:
        return {"provider": "exa", "env": "SET", "network": net, "status": f"FAIL ({type(exc).__name__})", "detail": redact_text(str(exc), 300)}


async def test_jina() -> dict[str, Any]:
    key = os.environ.get("JINA_API_KEY", "").strip()
    net = await asyncio.to_thread(check_dns_and_tls, "https://r.jina.ai")
    headers = {"Accept": "text/plain"}
    if key:
        headers["Authorization"] = f"Bearer {key}"
    t0 = time.monotonic()
    try:
        async with httpx.AsyncClient(timeout=20.0) as client:
            r = await client.get("https://r.jina.ai/https://example.com", headers=headers)
            return {
                "provider": "jina_reader",
                "env": "SET" if key else "KEYLESS",
                "network": net,
                "status": "OK" if r.status_code == 200 else "FAIL",
                "http_status": r.status_code,
                "latency_s": round(time.monotonic() - t0, 2),
                "detail": f"len={len(r.text)}" if r.status_code == 200 else redact_text(r.text, 200),
            }
    except Exception as exc:
        return {"provider": "jina_reader", "env": "SET" if key else "KEYLESS", "network": net, "status": f"FAIL ({type(exc).__name__})", "detail": redact_text(str(exc), 300)}


async def test_firecrawl() -> dict[str, Any]:
    key = os.environ.get("FIRECRAWL_API_KEY", "").strip()
    net = await asyncio.to_thread(check_dns_and_tls, "https://api.firecrawl.dev")
    if not key:
        return {"provider": "firecrawl", "env": "MISSING", "network": net, "status": "SKIPPED_MISSING_KEY"}
    t0 = time.monotonic()
    try:
        async with httpx.AsyncClient(timeout=20.0) as client:
            r = await client.post(
                "https://api.firecrawl.dev/v1/scrape",
                headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
                json={"url": "https://example.com", "formats": ["markdown"]},
            )
            return {
                "provider": "firecrawl",
                "env": "SET",
                "network": net,
                "status": "OK" if r.status_code == 200 else "FAIL",
                "http_status": r.status_code,
                "latency_s": round(time.monotonic() - t0, 2),
                "detail": redact_text(r.text, 200),
            }
    except Exception as exc:
        return {"provider": "firecrawl", "env": "SET", "network": net, "status": f"FAIL ({type(exc).__name__})", "detail": redact_text(str(exc), 300)}


async def main() -> None:
    reload_settings()
    s = get_settings()
    print("=== NOVARYX DIAGNOSTIC ===")
    print(f"Project root: {ROOT_DIR}")
    print(f"DB path: {s.db_path} (exists={s.db_path.exists()})")
    print(f"mock_mode={s.mock_mode} free_only_mode={s.free_only_mode} mock_research_when_no_key={s.mock_research_when_no_key}")
    print(f"Proxy/SSL env: {_proxy_env() or 'none'}")

    results = await asyncio.gather(
        *(test_llm_provider(p, m, u) for p, m, u in LLM_TARGETS),
        test_tavily(),
        test_exa(),
        test_jina(),
        test_firecrawl(),
    )
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
