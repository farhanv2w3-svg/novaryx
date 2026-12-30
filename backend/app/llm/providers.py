"""Provider adapters. All real LLM calls go through LiteLLM here — agents never call providers directly."""
from __future__ import annotations

import os
import re
import socket
import ssl
from dataclasses import dataclass, field
from typing import Any

try:
    import truststore

    truststore.inject_into_ssl()
except Exception:
    pass

from ..security import redact_text
from .errors import (
    InvalidKeyError,
    LLMError,
    MissingKeyError,
    ModelUnavailableError,
    NetworkError,
    ProviderUnavailableError,
    RateLimitError,
    RequestTimeoutError,
    SSLCertError,
    TokenLimitError,
    TransientError,
    UnknownProviderError,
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


def _extract_status_code(exc: Exception) -> int | None:
    for obj in (exc, getattr(exc, "__cause__", None), getattr(exc, "__context__", None)):
        if obj is None:
            continue
        status = getattr(obj, "status_code", None) or getattr(obj, "http_status", None) or getattr(obj, "code", None)
        if isinstance(status, int) and 100 <= status <= 599:
            return status
        response = getattr(obj, "response", None)
        if response is not None:
            r_status = getattr(response, "status_code", None)
            if isinstance(r_status, int) and 100 <= r_status <= 599:
                return r_status
    return None


def _has_ssl_cause(exc: Exception) -> bool:
    cur: BaseException | None = exc
    seen: set[int] = set()
    while cur is not None and id(cur) not in seen:
        seen.add(id(cur))
        if isinstance(cur, ssl.SSLError):
            return True
        cname = type(cur).__name__.lower()
        ctext = str(cur).lower()
        if "sslcertverificationerror" in cname or "certificate verify failed" in ctext or "self-signed certificate" in ctext or "ssl: certificate" in ctext:
            return True
        cur = cur.__cause__ or cur.__context__
    return False


def classify_exception(exc: Exception) -> Exception:
    if isinstance(exc, LLMError):
        return exc
    name = type(exc).__name__.lower()
    text = str(exc)
    low = text.lower()
    status = _extract_status_code(exc)
    message = redact_text(f"{type(exc).__name__}: {text}", 600)

    # 1. SSL / TLS certificate verification errors (must be checked before 500/OSError)
    if _has_ssl_cause(exc):
        return SSLCertError(message, http_status=status)

    # 2. Rate limit (HTTP 429)
    if status == 429 or "ratelimit" in name or "rate limit" in low or "too many requests" in low or ("quota exceeded" in low and "rate" in low):
        return RateLimitError(message, retry_after=_extract_retry_after(exc), http_status=status or 429)

    # 3. Authentication / authorization (HTTP 401 / 403)
    if status in (401, 403) or "authenticationerror" in name or "permissiondenied" in name or "invalid api key" in low or "incorrect api key" in low or "unauthorized" in low or "forbidden" in low:
        return InvalidKeyError(message, http_status=status)

    # 4. Token / context length errors
    if "contextlength" in name or "context window" in low or "maximum context length" in low or "too many tokens" in low or "token limit" in low:
        return TokenLimitError(message, http_status=status)

    # 5. Bad request / invalid or unknown model (HTTP 400, 404, 422)
    if status in (400, 404, 422) or "notfounderror" in name or "model_not_found" in low or "does not exist" in low or "unsupported" in low or "invalid model" in low:
        if "context" in low or ("token" in low and ("limit" in low or "length" in low)):
            return TokenLimitError(message, http_status=status)
        return ModelUnavailableError(message, http_status=status)

    # 6. Timeouts (HTTP 408 or timeout exceptions)
    if status == 408 or isinstance(exc, TimeoutError) or "timeout" in name or "timed out" in low or "timeout" in low:
        return RequestTimeoutError(message, http_status=status or 408)

    # 7. DNS & network connectivity errors
    if isinstance(exc, (ConnectionError, socket.gaierror, OSError)) or any(
        k in name for k in ("connection", "apiconnection", "network", "dns")
    ) or any(
        k in low for k in ("getaddrinfo", "name or service not known", "nodename nor servname", "cannot connect to host", "connection refused", "connection reset", "network is unreachable", "dns")
    ):
        return NetworkError(message, http_status=status)

    # 8. Upstream server errors (HTTP 5xx)
    if (status is not None and 500 <= status < 600) or "serviceunavailable" in name or "internalservererror" in name or "badgateway" in name or "gatewaytimeout" in name:
        return ProviderUnavailableError(message, http_status=status)

    # 9. Unknown provider exception — never misclassify as transient
    return UnknownProviderError(message, http_status=status)


async def litellm_complete(
    *,
    provider: str,
    model: str,
    messages: list[dict[str, str]],
    temperature: float = 0.2,
    max_tokens: int = 4096,
    json_mode: bool = True,
    timeout: float = 60.0,
) -> ProviderResponse:
    """Call a provider via LiteLLM. Raises classified LLM errors."""
    if provider == "mock":
        raise RuntimeError("mock provider must be handled by the router")
    if provider not in LITELLM_PREFIX:
        raise ModelUnavailableError(f"Unsupported provider '{provider}'")
    missing = missing_env(provider)
    if missing:
        raise MissingKeyError(f"Missing environment variables for {provider}: {', '.join(missing)}")

    try:
        import litellm  # lazy import keeps mock mode and tests fast
    except Exception as exc:  # pragma: no cover
        raise TransientError(f"LiteLLM is not available: {exc}") from exc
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
        kwargs["api_key"] = os.environ["GEMINI_API_KEY"]
    elif provider == "groq":
        kwargs["api_key"] = os.environ["GROQ_API_KEY"]
    elif provider == "openrouter":
        kwargs["api_key"] = os.environ["OPENROUTER_API_KEY"]
    elif provider == "cohere":
        kwargs["api_key"] = os.environ["COHERE_API_KEY"]
    elif provider == "nvidia_nim":
        kwargs["api_key"] = os.environ["NVIDIA_NIM_API_KEY"]
    elif provider == "cloudflare":
        account_id = os.environ["CLOUDFLARE_ACCOUNT_ID"]
        kwargs["api_key"] = os.environ["CLOUDFLARE_API_TOKEN"]
        kwargs["api_base"] = f"https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/run/"

    try:
        response = await litellm.acompletion(**kwargs)
    except Exception as exc:
        raise classify_exception(exc) from exc

    try:
        choice = response.choices[0]
        content = choice.message.content or ""
        finish_reason = getattr(choice, "finish_reason", None)
        if finish_reason == "length" and not content.strip():
            raise TokenLimitError("Provider returned empty content because max_tokens was exhausted (finish_reason=length)")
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
    except LLMError:
        raise
    except Exception as exc:
        raise TransientError(f"Unexpected response shape from provider: {redact_text(str(exc), 300)}") from exc
