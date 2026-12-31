"""LLM routing error types and classification."""
from __future__ import annotations


class LLMError(Exception):
    error_type = "llm_error"
    reason = "provider error"
    http_status: int | None = None

    def __init__(self, message: str = "", *, reason: str | None = None, http_status: int | None = None, provider_message: str | None = None):
        super().__init__(message)
        if reason is not None:
            self.reason = reason
        if http_status is not None:
            self.http_status = http_status
        # Short, already-redacted provider text (never a secret). Shown in API errors and the UI.
        self.provider_message = (provider_message if provider_message is not None else str(message or "")).strip()

    def summary(self, limit: int = 180) -> str:
        """Short readable reason: status + meaning + error type + short provider text."""
        base = self.reason or self.error_type
        if self.error_type and self.error_type not in base:
            base = f"{base} [{self.error_type}]"
        if self.provider_message:
            msg = self.provider_message.replace("\n", " ").strip()
            if msg and msg != base:
                base = f"{base}: {msg}"
        if len(base) > limit:
            base = base[: limit - 1] + "…"
        return base


class RateLimitError(LLMError):
    error_type = "rate_limited"
    reason = "429 quota used"

    def __init__(self, message: str = "", retry_after: float | None = None, **kwargs):
        kwargs.setdefault("http_status", 429)
        kwargs.setdefault("reason", "429 quota used")
        super().__init__(message, **kwargs)
        self.retry_after = retry_after


class InvalidKeyError(LLMError):
    error_type = "invalid_key"
    reason = "401 invalid key"

    def __init__(self, message: str = "", **kwargs):
        kwargs.setdefault("http_status", 401)
        kwargs.setdefault("reason", "401 invalid key")
        super().__init__(message, **kwargs)


class MissingKeyError(LLMError):
    error_type = "missing_key"
    reason = "missing key"


class ModelUnavailableError(LLMError):
    error_type = "model_unavailable"
    reason = "404 model not found"

    def __init__(self, message: str = "", **kwargs):
        kwargs.setdefault("reason", "404 model not found")
        super().__init__(message, **kwargs)


class TokenLimitError(LLMError):
    error_type = "token_limit"
    reason = "request too large"

    def __init__(self, message: str = "", **kwargs):
        kwargs.setdefault("http_status", 400)
        kwargs.setdefault("reason", "400 request too large")
        super().__init__(message, **kwargs)


class TransientError(LLMError):
    error_type = "transient"
    reason = "provider error"


class MalformedOutputError(LLMError):
    error_type = "malformed_output"
    reason = "bad model output"


class NoProviderAvailableError(LLMError):
    error_type = "no_provider_available"
    reason = "no provider available"

    def __init__(self, message: str, reasons: list[str] | None = None):
        super().__init__(message)
        self.reasons = reasons or []
