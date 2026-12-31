"""Provider adapters. All real LLM calls go through LiteLLM here — agents never call providers directly."""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from typing import Any

from ..security import redact_text
from .errors import (
    InvalidKeyError,
    LLMError,
    MissingKeyError,
    ModelUnavailableError,
    RateLimitError,
    TokenLimitError,
    TransientError,
)

# Environment variables required by each provider (values are never stored in the DB).
PROVIDER_ENV: dict[str, list[str]] = {
    "gemini": ["GEMINI_API_KEY"],
    "groq": ["GROQ_API_KEY"],
    "openrouter": ["OPENROUTER_API_KEY"],
    "cloudflare": ["CLOUDFLARE_ACCOUNT_ID", "CLOUDFLARE_API_TOKEN"],
    "cohere": ["COHERE_API_KEY"],
    "nvidia_nim": ["NVIDIA_NIM_API_KEY"],
    "mock": [],
}

# LiteLLM model prefixes. Model *names* come from the provider configuration table, never hardcoded here.
LITELLM_PREFIX: dict[str, str] = {
    "gemini": "gemini",
    "groq": "groq",
    "openrouter": "openrouter",
    "cloudflare": "cloudflare",
    "cohere": "cohere",
    "nvidia_nim": "nvidia_nim",
}

JSON_MODE_PROVIDERS = {"gemini", "groq", "openrouter", "cohere", "nvidia_nim"}


def missing_env(provider: str) -> list[str]:
    return [name for name in PROVIDER_ENV.get(provider, []) if not os.environ.get(name, "").strip()]


@dataclass
class ProviderResponse:
    content: str
    input_tokens: int = 0
    output_tokens: int = 0
    provider_remaining: dict[str, Any] | None = None
    raw_model: str = ""


def _estimate_tokens_from_text(text: str) -> int:
    return max(1, len(text) // 4)


def _extract_retry_after(exc: Exception) -> float | None:
    response = getattr(exc, "response", None)
    headers = None
    if response is not None:
        headers = getattr(response, "headers", None)
        if headers is None and isinstance(response, dict):
            headers = response.get("headers")
    if headers is not None:
        try:
            value = headers.get("retry-after") or headers.get("Retry-After")
        except Exception:
            value = None
        if value:
            try:
                return float(value)
            except (TypeError, ValueError):
                pass
    match = re.search(r"retry[-_ ]after[\"':=\s]+(\d+(?:\.\d+)?)", str(exc), re.IGNORECASE)
    if match:
        try:
            return float(match.group(1))
        except ValueError:
            return None
    return None


def _status_from_exception(exc: Exception) -> int | None:
    for attr in ("status_code", "http_status", "code"):
        value = getattr(exc, attr, None)
        if isinstance(value, int) and not isinstance(value, bool):
            return value
    response = getattr(exc, "response", None)
    if response is not None:
        value = getattr(response, "status_code", None)
        if isinstance(value, int):
            return value
    return None


def _short_provider_message(exc: Exception, limit: int = 180) -> str:
    text = re.sub(r"\s+", " ", str(exc) or type(exc).__name__).strip()
    return redact_text(text, limit).strip()


def classify_exception(exc: Exception) -> Exception:
    """Map a provider exception to a precise LLM error. Keeps HTTP status and short redacted text."""
    if isinstance(exc, LLMError):
        return exc
    name = type(exc).__name__.lower()
    low = str(exc).lower()
    status = _status_from_exception(exc)
    msg = _short_provider_message(exc)

    rate_hints = (
        "rate limit", "ratelimit", "rate_limit", "too many requests", "quota exceeded",
        "exceeded your current quota", "resource_exhausted", "resource exhausted",
        "insufficient_quota", "tokens per minute", "requests per minute", "requests per day",
    )
    if status == 429 or "ratelimit" in name or "rate_limit" in name or any(h in low for h in rate_hints):
        code = status or 429
        return RateLimitError(
            msg, retry_after=_extract_retry_after(exc), reason=f"{code} quota used", http_status=code, provider_message=msg
        )

    auth_hints = (
        "invalid api key", "api key not valid", "api_key_invalid", "incorrect api key",
        "invalid authentication", "invalid x-api-key", "unauthorized", "authentication failed",
        "invalid credentials", "permission denied",
    )
    if status == 401 or "authenticationerror" in name or "invalidkey" in name or any(h in low for h in auth_hints):
        code = status or 401
        return InvalidKeyError(msg, reason=f"{code} invalid key", http_status=code, provider_message=msg)

    token_hints = (
        "context length", "context window", "maximum context", "too many tokens", "token limit",
        "contextwindowexceeded", "contextlength", "reduce the length", "prompt is too long",
        "input too long", "request too large", "input token limit",
    )
    if any(h in name for h in ("contextlength", "contextwindowexceeded")) or any(h in low for h in token_hints):
        code = status or 400
        return TokenLimitError(msg, reason=f"{code} request too large", http_status=code, provider_message=msg)

    model_hints = (
        "model not found", "model_not_found", "no such model", "unknown model", "invalid model",
        "model is not available", "model unavailable", "does not exist", "not supported",
        "unsupported model", "deprecated", "decommissioned", "not a valid model",
    )
    if status == 404 or "notfounderror" in name or "modelnotfound" in name or "model_not_found" in low:
        code = status or 404
        return ModelUnavailableError(msg, reason=f"{code} model not found", http_status=code, provider_message=msg)
    if any(h in low for h in model_hints):
        code = status or 400
        return ModelUnavailableError(msg, reason=f"{code} model not available", http_status=code, provider_message=msg)

    if "timeout" in name or "timedout" in name or "timed out" in low or "timeout" in low or status in (408, 504):
        code = status or 408
        return TransientError(msg, reason=f"{code} timeout", http_status=status, provider_message=msg)

    ssl_hint = "ssl" in name or "certificate" in name or "certificate" in low or "ssl" in low
    net_hints = (
        "connection error", "connectionerror", "failed to connect", "connection refused",
        "connection reset", "name or service not known", "getaddrinfo", "nodename nor servname",
        "temporary failure in name resolution", "network is unreachable", "network error",
        "max retries exceeded", "proxyerror", "proxy error", "econnrefused", "econnreset",
        "apiconnection", "connecterror", "dns", "proxy",
    )
    if any(h in name for h in ("connection", "connecterror", "networkerror", "dnserror", "sslerror", "proxyerror")) or any(h in low for h in net_hints) or ssl_hint:
        reason = "ssl/certificate error" if ssl_hint else "network unreachable"
        return TransientError(msg, reason=reason, http_status=status, provider_message=msg)

    if status is not None and 500 <= status < 600:
        return TransientError(msg, reason=f"{status} server error", http_status=status, provider_message=msg)
    if "serviceunavailable" in name:
        return TransientError(msg, reason="503 server error", http_status=503, provider_message=msg)
    if "internalservererror" in name:
        return TransientError(msg, reason="500 server error", http_status=500, provider_message=msg)
    if status == 403:
        return TransientError(msg, reason="403 forbidden", http_status=403, provider_message=msg)
    if status in (400, 422):
        err = TransientError(msg, reason=f"{status} bad request", http_status=status, provider_message=msg)
        err.retryable = False  # deterministic request error: do not retry, go to the next provider
        return err
    if "apierror" in name:
        return TransientError(msg, reason="provider API error", http_status=status, provider_message=msg)
    if isinstance(exc, (TimeoutError, ConnectionError, OSError)):
        return TransientError(msg, reason="network unreachable", provider_message=msg)
    return TransientError(
        msg,
        reason=(f"{status} unexpected {type(exc).__name__}" if status else f"unexpected {type(exc).__name__}"),
        http_status=status,
        provider_message=msg,
    )


async def litellm_complete(
    *,
    provider: str,
    model: str,
    messages: list[dict[str, str]],
    temperature: float = 0.2,
    max_tokens: int = 4096,
    json_mode: bool = True,
    timeout: float = 60.0,
    credential: dict[str, str] | None = None,
) -> ProviderResponse:
    """Call a provider via LiteLLM. Raises classified LLM errors.

    ``credential`` carries a signed-in user's own personal API key (and Cloudflare
    Account ID). When it is given, the platform environment keys are not used for
    that call. When it is None, the platform environment keys work exactly as before.
    """
    if provider == "mock":
        raise RuntimeError("mock provider must be handled by the router")
    if provider not in LITELLM_PREFIX:
        raise ModelUnavailableError(f"Unsupported provider '{provider}'")
    if credential is None:
        missing = missing_env(provider)
        if missing:
            raise MissingKeyError(f"Missing environment variables for {provider}: {', '.join(missing)}")
    personal_key = (credential or {}).get("api_key", "").strip()

    try:
        import litellm  # lazy import keeps mock mode and tests fast
    except Exception as exc:  # pragma: no cover
        raise TransientError(f"LiteLLM is not available: {exc}", reason="litellm not installed or failed to load") from exc
    # Newer free models (for example gemini-3.5-flash-lite) reject some sampling
    # parameters such as temperature. Let LiteLLM drop unsupported parameters
    # instead of failing the call.
    litellm.drop_params = True

    kwargs: dict[str, Any] = {
        "model": f"{LITELLM_PREFIX[provider]}/{model}",
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens,
        "timeout": timeout,
        "num_retries": 0,  # retries are owned by our router, never by LiteLLM
    }
    if json_mode and provider in JSON_MODE_PROVIDERS:
        kwargs["response_format"] = {"type": "json_object"}

    if provider == "gemini":
        kwargs["api_key"] = personal_key or os.environ["GEMINI_API_KEY"]
    elif provider == "groq":
        kwargs["api_key"] = personal_key or os.environ["GROQ_API_KEY"]
    elif provider == "openrouter":
        kwargs["api_key"] = personal_key or os.environ["OPENROUTER_API_KEY"]
    elif provider == "cohere":
        kwargs["api_key"] = personal_key or os.environ["COHERE_API_KEY"]
    elif provider == "nvidia_nim":
        kwargs["api_key"] = personal_key or os.environ["NVIDIA_NIM_API_KEY"]
    elif provider == "cloudflare":
        account_id = ((credential or {}).get("account_id", "").strip() if credential is not None else "") or os.environ.get("CLOUDFLARE_ACCOUNT_ID", "")
        api_token = personal_key or os.environ.get("CLOUDFLARE_API_TOKEN", "")
        if credential is not None and (not personal_key or not account_id):
            raise MissingKeyError("Missing personal Cloudflare API token or Account ID")
        kwargs["api_key"] = api_token
        kwargs["api_base"] = f"https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/run/"

    try:
        response = await litellm.acompletion(**kwargs)
    except Exception as exc:
        raise classify_exception(exc) from exc

    try:
        choice = response.choices[0]
        content = choice.message.content or ""
        finish_reason = getattr(choice, "finish_reason", None)
        if finish_reason == "length":
            # Output was cut off — treat as transient/malformed so the router can repair or fall back.
            pass
        usage = getattr(response, "usage", None)
        input_tokens = int(getattr(usage, "prompt_tokens", 0) or 0) if usage is not None else 0
        output_tokens = int(getattr(usage, "completion_tokens", 0) or 0) if usage is not None else 0
        raw_model = str(getattr(response, "model", "") or "")
        return ProviderResponse(
            content=content,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            raw_model=raw_model,
        )
    except Exception as exc:
        raise TransientError(
            f"Unexpected response shape from provider: {redact_text(str(exc), 300)}", reason="unexpected response shape"
        ) from exc
