"""LLM routing error types and classification."""
from __future__ import annotations

from typing import Optional


class LLMError(Exception):
    error_type = "llm_error"

    def __init__(self, message: str, *, http_status: Optional[int] = None):
        super().__init__(message)
        self.http_status = http_status


class RateLimitError(LLMError):
    error_type = "rate_limited"

    def __init__(self, message: str, retry_after: float | None = None, *, http_status: Optional[int] = 429):
        super().__init__(message, http_status=http_status)
        self.retry_after = retry_after


class InvalidKeyError(LLMError):
    error_type = "invalid_key"


class MissingKeyError(LLMError):
    error_type = "missing_key"


class ModelUnavailableError(LLMError):
    error_type = "model_unavailable"


class TokenLimitError(LLMError):
    error_type = "token_limit"


class SSLCertError(LLMError):
    error_type = "ssl_error"


class TransientError(LLMError):
    error_type = "transient"


class NetworkError(TransientError):
    error_type = "network_error"


class RequestTimeoutError(TransientError):
    error_type = "timeout"


class ProviderUnavailableError(TransientError):
    error_type = "provider_unavailable"


class UnknownProviderError(LLMError):
    error_type = "unknown_error"


class MalformedOutputError(LLMError):
    error_type = "malformed_output"


class NoProviderAvailableError(LLMError):
    error_type = "no_provider_available"

    def __init__(
        self,
        message: str,
        reasons: list[str] | None = None,
        attempts: list[dict] | None = None,
    ):
        super().__init__(message)
        self.reasons = reasons or []
        self.attempts = attempts or []
