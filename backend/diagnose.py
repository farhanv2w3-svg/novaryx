"""NOVARYX provider diagnostics.

Run from the backend folder:
    .venv\\Scripts\\python diagnose.py

It loads the project .env (same rules as the app), prints which key NAMES are
present (never values), makes ONE tiny direct call per provider, and prints a
short table. It does not touch the database and never prints secrets.
"""
from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = BACKEND_DIR.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))


def load_env_files() -> list[str]:
    """Load KEY=VALUE from <project>/.env (and backend/.env if present) without overriding real env vars."""
    loaded: list[str] = []
    for env_file in (PROJECT_ROOT / ".env", BACKEND_DIR / ".env"):
        if not env_file.is_file():
            continue
        try:
            for raw in env_file.read_text(encoding="utf-8").splitlines():
                line = raw.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, value = line.split("=", 1)
                key = key.strip()
                value = value.strip().strip('"').strip("'")
                if key and key not in os.environ:
                    os.environ[key] = value
        except OSError as exc:
            print(f"Could not read {env_file.name}: {type(exc).__name__}")
            continue
        loaded.append(str(env_file))
    return loaded


def routing_models() -> dict[str, str]:
    """Model ID per provider from backend/config/routing.json (read only)."""
    import json

    path = BACKEND_DIR / "config" / "routing.json"
    out: dict[str, str] = {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        for item in data.get("providers", []):
            provider = item.get("provider")
            if provider and provider not in out:
                out[provider] = str(item.get("model", ""))
    except Exception as exc:
        print(f"Could not read config/routing.json: {type(exc).__name__}")
    return out


def main() -> int:
    loaded = load_env_files()
    if loaded:
        print("Loaded .env from: " + ", ".join(loaded))
    else:
        print("No .env file found at " + str(PROJECT_ROOT / ".env"))

    from app.llm.providers import LITELLM_PREFIX, PROVIDER_ENV, classify_exception, missing_env
    from app.security import redact_text

    print("\nKey names in the environment (values are never shown):")
    key_names = sorted({name for names in PROVIDER_ENV.values() for name in names} | {"TAVILY_API_KEY"})
    for name in key_names:
        present = bool(os.environ.get(name, "").strip())
        print(f"  {name}: {'set' if present else 'missing'}")

    print("\nLLM_MOCK_MODE=%s  FREE_ONLY_MODE=%s" % (
        os.environ.get("LLM_MOCK_MODE", "(not set)"),
        os.environ.get("FREE_ONLY_MODE", "(not set)"),
    ))
    print("This script calls providers directly (not the app router). Mock mode is not used here.")

    try:
        import litellm

        litellm.drop_params = True
    except Exception as exc:
        print(f"\nlitellm could not be imported: {type(exc).__name__}: {redact_text(str(exc), 200)}")
        print("Run this with the project virtual environment: .venv\\Scripts\\python diagnose.py")
        return 1

    models = routing_models()
    providers = ["gemini", "groq", "openrouter"]
    rows: list[tuple[str, str, str, str, str]] = []

    async def test_provider(provider: str) -> tuple[str, str, str, str, str]:
        model = models.get(provider, "(no model in routing.json)")
        missing = missing_env(provider)
        if missing:
            return (provider, model, "-", "skipped", "missing key: " + ", ".join(missing))
        if not model or model.startswith("(") or provider not in LITELLM_PREFIX:
            return (provider, model, "-", "skipped", "no model configured")
        key = os.environ.get(PROVIDER_ENV[provider][0], "")
        try:
            response = await litellm.acompletion(
                model=f"{LITELLM_PREFIX[provider]}/{model}",
                messages=[{"role": "user", "content": "Reply with OK"}],
                max_tokens=5,
                timeout=30,
                num_retries=0,
                api_key=key,
            )
            content = ""
            try:
                content = (response.choices[0].message.content or "").strip()
            except Exception:
                content = ""
            reply = content[:20] if content else "(empty reply, but HTTP 200)"
            return (provider, model, "200", "OK", redact_text(reply, 60))
        except Exception as exc:
            err = classify_exception(exc)
            status = getattr(err, "http_status", None)
            status_text = str(status) if status else "-"
            reason = getattr(err, "reason", "") or getattr(err, "error_type", type(exc).__name__)
            message = getattr(err, "provider_message", "") or str(err)
            message = redact_text(message, 160).replace("\n", " ").strip()
            error_type = getattr(err, "error_type", type(exc).__name__)
            detail = f"{type(exc).__name__} -> {error_type}: {reason}"
            if message and message.lower() not in detail.lower():
                detail += f" | {message}"
            return (provider, model, status_text, "FAIL", redact_text(detail, 220))

    async def run() -> None:
        for provider in providers:
            rows.append(await test_provider(provider))

    asyncio.run(run())

    # Cloudflare is optional and stays off the main table unless its keys are set.
    cf_missing = missing_env("cloudflare")
    cf_row = None
    if not cf_missing:
        cf_row = asyncio.run(test_provider("cloudflare"))
    else:
        print("\nCloudflare skipped (missing key: " + ", ".join(cf_missing) + ")")

    print("\nResult per provider:")
    for provider, model, status, result, detail in rows:
        print(f"  [{result}] {provider} | model={model} | HTTP {status} | {detail}")
    if cf_row:
        provider, model, status, result, detail = cf_row
        print(f"  [{result}] {provider} | model={model} | HTTP {status} | {detail}")

    print("\nSummary table:")
    header = ("Provider", "Model", "HTTP", "Result", "Reason")
    table = [(p, m, s, r, d) for p, m, s, r, d in rows]
    if cf_row:
        table.append(cf_row)
    widths = [max(len(str(row[i])) for row in ([header] + table)) for i in range(5)]
    widths[3] = min(widths[3], 8)
    widths[0] = min(widths[0], 12)
    widths[1] = min(widths[1], 42)
    widths[2] = min(widths[2], 5)

    def line(values: tuple[str, ...]) -> str:
        return "  ".join(str(v)[: widths[i]].ljust(widths[i]) for i, v in enumerate(values))

    print(line(header))
    print(line(tuple("-" * w for w in widths)))
    for provider, model, status, result, detail in table:
        print(line((provider, model, status, result, detail)))

    ok_count = sum(1 for row in table if row[3] == "OK")
    fail_count = sum(1 for row in table if row[3] == "FAIL")
    print(f"\n{ok_count} provider(s) OK, {fail_count} failed. No database was touched and no secret was printed.")
    if fail_count:
        print("If a provider failed, send this table back. It shows the real HTTP status and reason.")
    return 0 if fail_count == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
