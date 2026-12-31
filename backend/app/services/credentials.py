"""User-level API credential storage, encryption, connection tests and personal usage.

Secrets are encrypted at rest with Fernet (AES-128-CBC + HMAC-SHA256) using the
server-side CREDENTIAL_ENCRYPTION_KEY environment variable. If that variable is
missing or invalid, credential operations fail closed with a clear error and no
plaintext fallback is ever used.
"""
from __future__ import annotations

import os
from typing import Any, Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import session_scope
from ..errors import AppError
from ..models import ProviderUsageEvent, Project, User, UserCredential
from ..security import redact_text

ENV_NAME = "CREDENTIAL_ENCRYPTION_KEY"
GUEST_ROLE = "guest"

# Provider catalogue shown on the API Integrations page. ``adapter`` is the real
# existing adapter in this backend: LiteLLM for LLM providers and the EYES
# research tools for search and extraction providers.
PROVIDER_SPECS: list[dict[str, Any]] = [
    {
        "id": "gemini",
        "name": "Google Gemini",
        "group": "AI",
        "description": "Google Gemini models used by the orchestrator, research, architect and critique agents.",
        "env_name": "GEMINI_API_KEY",
        "requires_account_id": False,
        "models": ["gemini-3.5-flash-lite", "gemini-2.5-flash", "gemini-2.5-pro"],
        "adapter": "LiteLLM (gemini)",
    },
    {
        "id": "groq",
        "name": "Groq",
        "group": "AI",
        "description": "Fast Groq-hosted open models through the existing LiteLLM adapter.",
        "env_name": "GROQ_API_KEY",
        "requires_account_id": False,
        "models": ["openai/gpt-oss-120b", "llama-3.3-70b-versatile"],
        "adapter": "LiteLLM (groq)",
    },
    {
        "id": "openrouter",
        "name": "OpenRouter",
        "group": "AI",
        "description": "OpenRouter model gateway with access to free and paid models.",
        "env_name": "OPENROUTER_API_KEY",
        "requires_account_id": False,
        "models": ["nvidia/nemotron-3.5-lightning:free", "meta-llama/llama-3.3-70b-instruct:free"],
        "adapter": "LiteLLM (openrouter)",
    },
    {
        "id": "cloudflare",
        "name": "Cloudflare Workers AI",
        "group": "AI",
        "description": "Cloudflare Workers AI models. Needs both an API token and the Cloudflare Account ID.",
        "env_name": "CLOUDFLARE_API_TOKEN",
        "requires_account_id": True,
        "models": ["@cf/meta/llama-3.1-8b-instruct"],
        "adapter": "LiteLLM (cloudflare)",
    },
    {
        "id": "cohere",
        "name": "Cohere",
        "group": "AI",
        "description": "Cohere command models through the existing LiteLLM adapter. The platform routing row is disabled by default.",
        "env_name": "COHERE_API_KEY",
        "requires_account_id": False,
        "models": ["command-r-plus", "command-r"],
        "adapter": "LiteLLM (cohere)",
    },
    {
        "id": "nvidia_nim",
        "name": "NVIDIA NIM",
        "group": "AI",
        "description": "NVIDIA NIM hosted models through the existing LiteLLM adapter. The platform routing row is disabled by default.",
        "env_name": "NVIDIA_NIM_API_KEY",
        "requires_account_id": False,
        "models": ["meta/llama-3.3-70b-instruct"],
        "adapter": "LiteLLM (nvidia_nim)",
    },
    {
        "id": "tavily",
        "name": "Tavily",
        "group": "Research",
        "description": "Primary web search and page extraction for the Research Agent.",
        "env_name": "TAVILY_API_KEY",
        "requires_account_id": False,
        "models": [],
        "adapter": "ResearchTools (tavily search + extract)",
    },
    {
        "id": "exa",
        "name": "Exa",
        "group": "Research",
        "description": "Secondary semantic web search for the Research Agent.",
        "env_name": "EXA_API_KEY",
        "requires_account_id": False,
        "models": [],
        "adapter": "ResearchTools (exa search)",
    },
    {
        "id": "jina",
        "name": "Jina Reader",
        "group": "Research",
        "description": "Reads public pages as clean text for the Research Agent.",
        "env_name": "JINA_API_KEY",
        "requires_account_id": False,
        "models": [],
        "adapter": "ResearchTools (jina reader)",
    },
    {
        "id": "firecrawl",
        "name": "Firecrawl",
        "group": "Research",
        "description": "Scrapes public pages to markdown for the Research Agent.",
        "env_name": "FIRECRAWL_API_KEY",
        "requires_account_id": False,
        "models": [],
        "adapter": "ResearchTools (firecrawl scrape)",
    },
]

PROVIDERS_BY_ID: dict[str, dict[str, Any]] = {p["id"]: p for p in PROVIDER_SPECS}
AI_PROVIDERS = {p["id"] for p in PROVIDER_SPECS if p["group"] == "AI"}
RESEARCH_PROVIDERS = {p["id"] for p in PROVIDER_SPECS if p["group"] == "Research"}


class CredentialEncryptionError(AppError):
    status_code = 503
    code = "credential_encryption_unavailable"

    def __init__(self, message: str = ""):
        super().__init__(
            message
            or "Credential storage is not configured. Set CREDENTIAL_ENCRYPTION_KEY on the server to save or use personal API keys."
        )


# ------------------------------------------------------------------ crypto


def _fernet():
    raw = os.environ.get(ENV_NAME, "").strip()
    if not raw:
        raise CredentialEncryptionError()
    try:
        from cryptography.fernet import Fernet
    except Exception as exc:  # pragma: no cover - dependency missing
        raise CredentialEncryptionError("Credential encryption library is not available on the server.") from exc
    try:
        return Fernet(raw.encode("utf-8"))
    except Exception as exc:
        raise CredentialEncryptionError("CREDENTIAL_ENCRYPTION_KEY is not a valid Fernet key.") from exc


def encryption_configured() -> bool:
    try:
        _fernet()
        return True
    except CredentialEncryptionError:
        return False


def encrypt_key(plain: str) -> str:
    if not plain or not plain.strip():
        raise ValueError("API key is empty")
    return _fernet().encrypt(plain.strip().encode("utf-8")).decode("ascii")


def decrypt_key(token: str) -> str:
    fernet = _fernet()
    try:
        return fernet.decrypt(token.encode("ascii")).decode("utf-8")
    except Exception as exc:
        raise CredentialEncryptionError("Stored credential cannot be decrypted with the current CREDENTIAL_ENCRYPTION_KEY.") from exc


def mask_key(plain: str) -> str:
    key = (plain or "").strip()
    if len(key) >= 8:
        return "••••••••" + key[-4:]
    return "••••"


def scrub(text: str, secret: Optional[str] = None) -> str:
    """Remove a submitted key and any common key shape from an error message."""
    out = str(text or "")
    if secret:
        s = secret.strip()
        if len(s) >= 4:
            out = out.replace(s, "[REDACTED]")
    return redact_text(out, 400)


# ------------------------------------------------------------------ DB helpers


def credential_public(row: UserCredential) -> dict[str, Any]:
    return {
        "provider": row.provider,
        "connected": True,
        "status": row.status,
        "mask": row.key_mask,
        "account_id": row.account_id,
        "model": row.model,
        "last_error": row.last_error,
        "last_tested_at": row.last_tested_at.isoformat() if row.last_tested_at else None,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }


def get_owned_credential(db: Session, user_id: int, provider: str) -> Optional[UserCredential]:
    return db.scalar(select(UserCredential).where(UserCredential.user_id == user_id, UserCredential.provider == provider))


def list_owned_credentials(db: Session, user_id: int) -> dict[str, UserCredential]:
    rows = db.scalars(select(UserCredential).where(UserCredential.user_id == user_id)).all()
    return {row.provider: row for row in rows}


def load_personal_credentials(user_id: Optional[int]) -> tuple[dict[str, dict[str, str]], Optional[str]]:
    """Decrypted personal credentials for the signed-in user, keyed by provider id.

    The second value is a chain note when a stored key cannot be decrypted because
    CREDENTIAL_ENCRYPTION_KEY is missing or invalid. In that case the personal key
    is never used and no plaintext fallback exists.
    """
    if not user_id:
        return {}, None
    try:
        with session_scope() as session:
            user = session.get(User, user_id)
            if user is None or user.role == GUEST_ROLE:
                return {}, None
            rows = session.scalars(select(UserCredential).where(UserCredential.user_id == user_id)).all()
            out: dict[str, dict[str, str]] = {}
            for row in rows:
                try:
                    plain = decrypt_key(row.encrypted_key)
                except CredentialEncryptionError:
                    return {}, "personal_key_unavailable (CREDENTIAL_ENCRYPTION_KEY missing or invalid)"
                out[row.provider] = {
                    "api_key": plain,
                    "account_id": row.account_id or "",
                    "model": row.model or "",
                }
            return out, None
    except Exception:
        return {}, None


def user_for_project(project_id: Optional[int]) -> Optional[int]:
    """Return the signed-in owner user id for a project. Guests and anonymous calls return None."""
    if project_id is None:
        return None
    try:
        with session_scope() as session:
            project = session.get(Project, project_id)
            if project is None:
                return None
            user = session.get(User, project.user_id)
            if user is None or user.role == GUEST_ROLE:
                return None
            return user.id
    except Exception:
        return None


def record_usage(
    user_id: Optional[int],
    provider: str,
    model: str,
    key_source: str,
    status: str,
    input_tokens: int = 0,
    output_tokens: int = 0,
) -> None:
    """Record one real provider request for the signed-in user's personal usage view."""
    if not user_id:
        return
    try:
        with session_scope() as session:
            session.add(
                ProviderUsageEvent(
                    user_id=user_id,
                    provider=provider,
                    model=(model or "")[:160],
                    key_source="personal" if key_source == "personal" else "platform",
                    status=status,
                    input_tokens=max(0, int(input_tokens or 0)),
                    output_tokens=max(0, int(output_tokens or 0)),
                )
            )
    except Exception:
        # Usage recording must never break a real request.
        return


def usage_summary(db: Session, user_id: int) -> list[dict[str, Any]]:
    rows = db.scalars(select(ProviderUsageEvent).where(ProviderUsageEvent.user_id == user_id)).all()
    grouped: dict[tuple[str, str, str], dict[str, Any]] = {}
    for ev in rows:
        key = (ev.provider, ev.model or "", ev.key_source)
        item = grouped.get(key)
        if item is None:
            item = {
                "provider": ev.provider,
                "model": ev.model or "",
                "key_source": ev.key_source,
                "request_count": 0,
                "success_count": 0,
                "input_tokens": 0,
                "output_tokens": 0,
                "total_tokens": 0,
                "last_success_at": None,
                "last_request_at": None,
            }
            grouped[key] = item
        item["request_count"] += 1
        item["input_tokens"] += ev.input_tokens or 0
        item["output_tokens"] += ev.output_tokens or 0
        item["total_tokens"] += (ev.input_tokens or 0) + (ev.output_tokens or 0)
        stamp = ev.created_at.isoformat() if ev.created_at else None
        if stamp and (item["last_request_at"] is None or stamp > item["last_request_at"]):
            item["last_request_at"] = stamp
        if ev.status == "success":
            item["success_count"] += 1
            if stamp and (item["last_success_at"] is None or stamp > item["last_success_at"]):
                item["last_success_at"] = stamp
    creds = list_owned_credentials(db, user_id)
    out = []
    for item in grouped.values():
        cred = creds.get(item["provider"])
        item["connection_status"] = cred.status if cred else None
        item["connected"] = cred is not None
        out.append(item)
    out.sort(key=lambda i: (i["provider"], i["model"], i["key_source"]))
    return out


# ------------------------------------------------------------------ connection tests


def _http_error_message(exc: Exception, secret: Optional[str]) -> str:
    response = getattr(exc, "response", None)
    status = getattr(response, "status_code", None)
    if status in (401, 403):
        return f"Invalid API key (HTTP {status})."
    if status == 429:
        return "Provider rate limit reached (HTTP 429). Try again later."
    if status:
        return f"Provider returned HTTP {status}."
    return "Connection failed: " + scrub(str(exc) or type(exc).__name__, secret)


async def _test_research(provider: str, api_key: str) -> tuple[bool, str]:
    import httpx

    timeout = 20.0
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            if provider == "tavily":
                resp = await client.post(
                    "https://api.tavily.com/search",
                    headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                    json={"query": "NOVARYX connection test", "max_results": 1, "search_depth": "basic"},
                )
            elif provider == "exa":
                resp = await client.post(
                    "https://api.exa.ai/search",
                    headers={"x-api-key": api_key, "Content-Type": "application/json"},
                    json={"query": "NOVARYX connection test", "numResults": 1},
                )
            elif provider == "jina":
                resp = await client.get(
                    "https://r.jina.ai/https://example.com",
                    headers={"Authorization": f"Bearer {api_key}", "Accept": "text/plain"},
                )
            elif provider == "firecrawl":
                resp = await client.post(
                    "https://api.firecrawl.dev/v1/scrape",
                    headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                    json={"url": "https://example.com", "formats": ["markdown"], "onlyMainContent": True},
                )
            else:
                return False, "Unsupported provider."
        if resp.status_code in (401, 403):
            return False, f"Invalid API key (HTTP {resp.status_code})."
        if resp.status_code >= 400:
            return False, f"Provider returned HTTP {resp.status_code}."
        return True, f"Connection successful with {PROVIDERS_BY_ID[provider]['name']}."
    except Exception as exc:
        return False, _http_error_message(exc, api_key)


async def test_connection(
    provider: str,
    api_key: str,
    *,
    account_id: Optional[str] = None,
    model: Optional[str] = None,
) -> tuple[bool, str]:
    """Make one real, small provider request with the supplied key. Never returns the key."""
    key = (api_key or "").strip()
    if not key:
        return False, "Enter an API key first."
    spec = PROVIDERS_BY_ID.get(provider)
    if spec is None:
        return False, "Unsupported provider."
    if provider in RESEARCH_PROVIDERS:
        return await _test_research(provider, key)

    from ..llm.errors import InvalidKeyError, LLMError
    from ..llm.providers import litellm_complete

    chosen_model = (model or "").strip() or (spec["models"][0] if spec["models"] else "")
    if not chosen_model:
        return False, "Select a model first."
    credential = {"api_key": key, "account_id": (account_id or "").strip()}
    if provider == "cloudflare" and not credential["account_id"]:
        return False, "Account ID is required for Cloudflare Workers AI."
    try:
        await litellm_complete(
            provider=provider,
            model=chosen_model,
            messages=[{"role": "user", "content": "Reply with the word OK."}],
            temperature=0.0,
            max_tokens=8,
            json_mode=False,
            timeout=25.0,
            credential=credential,
        )
    except LLMError as exc:
        msg = exc.summary()
        if isinstance(exc, InvalidKeyError) or exc.http_status in (401, 403):
            return False, "Invalid API key (" + scrub(msg, key) + ")"
        return False, "Connection failed: " + scrub(msg, key)
    except Exception as exc:
        return False, "Connection failed: " + scrub(str(exc) or type(exc).__name__, key)
    return True, f"Connection successful with {spec['name']} ({chosen_model})."
