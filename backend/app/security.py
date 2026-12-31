"""Security helpers: password hashing, signed tokens, redaction, URL validation."""
from __future__ import annotations

import base64
import hashlib
import hmac
import ipaddress
import json
import re
import socket
import time
from typing import Any
from urllib.parse import urlparse

from .config import get_settings

PBKDF2_ITERATIONS = 260_000

# ------------------------------------------------------------------ passwords


def hash_password(password: str) -> str:
    salt = os_urandom(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, PBKDF2_ITERATIONS)
    return f"pbkdf2_sha256${PBKDF2_ITERATIONS}${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        scheme, iterations, salt_hex, digest_hex = stored.split("$")
        if scheme != "pbkdf2_sha256":
            return False
        digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), bytes.fromhex(salt_hex), int(iterations))
        return hmac.compare_digest(digest.hex(), digest_hex)
    except Exception:
        return False


def os_urandom(n: int) -> bytes:
    import os

    return os.urandom(n)


# ------------------------------------------------------------------ tokens


def _b64encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64decode(data: str) -> bytes:
    pad = "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode(data + pad)


def create_token(user_id: int, role: str = "user") -> str:
    settings = get_settings()
    payload = {"uid": user_id, "role": role, "exp": int(time.time()) + settings.token_ttl_seconds}
    body = _b64encode(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    sig = hmac.new(settings.secret_key.encode("utf-8"), body.encode("ascii"), hashlib.sha256).digest()
    return f"{body}.{_b64encode(sig)}"


def decode_token(token: str) -> dict[str, Any] | None:
    settings = get_settings()
    try:
        body, sig = token.split(".", 1)
        expected = hmac.new(settings.secret_key.encode("utf-8"), body.encode("ascii"), hashlib.sha256).digest()
        if not hmac.compare_digest(_b64decode(sig), expected):
            return None
        payload = json.loads(_b64decode(body))
        if int(payload.get("exp", 0)) < int(time.time()):
            return None
        return payload
    except Exception:
        return None


# ------------------------------------------------------------------ redaction

_SECRET_PATTERNS = [
    (re.compile(r"AIza[0-9A-Za-z\-_]{20,}"), "[REDACTED_GEMINI_KEY]"),
    (re.compile(r"gsk_[0-9A-Za-z]{16,}"), "[REDACTED_GROQ_KEY]"),
    (re.compile(r"sk-or-v1-[0-9A-Za-z\-_]{16,}"), "[REDACTED_OPENROUTER_KEY]"),
    (re.compile(r"sk-[0-9A-Za-z\-_]{16,}"), "[REDACTED_API_KEY]"),
    (re.compile(r"tvly-[0-9A-Za-z\-_]{10,}"), "[REDACTED_TAVILY_KEY]"),
    (re.compile(r"(?i)bearer\s+[0-9A-Za-z\-_.=]{12,}"), "Bearer [REDACTED]"),
    (re.compile(r"(?i)(api[_-]?key|token|secret|password)\s*[:=]\s*[\"']?[^\s\"',}]{6,}"), r"\1=[REDACTED]"),
]
_SENSITIVE_ENV = (
    "GEMINI_API_KEY",
    "GROQ_API_KEY",
    "OPENROUTER_API_KEY",
    "CLOUDFLARE_API_TOKEN",
    "CLOUDFLARE_ACCOUNT_ID",
    "TAVILY_API_KEY",
    "EXA_API_KEY",
    "JINA_API_KEY",
    "FIRECRAWL_API_KEY",
    "COHERE_API_KEY",
    "NVIDIA_NIM_API_KEY",
    "SECRET_KEY",
    "CREDENTIAL_ENCRYPTION_KEY",
)


def redact_text(value: str, limit: int = 4000) -> str:
    out = value or ""
    for env_name in _SENSITIVE_ENV:
        import os

        secret = os.environ.get(env_name, "").strip()
        if secret and len(secret) >= 6:
            out = out.replace(secret, "[REDACTED]")
    for pattern, repl in _SECRET_PATTERNS:
        out = pattern.sub(repl, out)
    if len(out) > limit:
        out = out[:limit] + "…[truncated]"
    return out


def redact_obj(value: Any) -> Any:
    if isinstance(value, str):
        return redact_text(value)
    if isinstance(value, list):
        return [redact_obj(v) for v in value]
    if isinstance(value, dict):
        return {k: ("[REDACTED]" if _is_secret_key(k) else redact_obj(v)) for k, v in value.items()}
    return value


def _is_secret_key(key: str) -> bool:
    low = key.lower()
    return any(part in low for part in ("api_key", "apikey", "password", "secret", "token", "authorization"))


# ------------------------------------------------------------------ URL / SSRF

BLOCKED_HOSTNAMES = {
    "localhost",
    "localhost.localdomain",
    "metadata.google.internal",
    "metadata.goog",
    "instance-data",
    "metadata",
}


class UnsafeURLError(ValueError):
    pass


def validate_public_url(url: str, resolve_dns: bool = True) -> str:
    """Validate a user-supplied URL. Raises UnsafeURLError when unsafe. Returns normalized URL."""
    if not url or not isinstance(url, str):
        raise UnsafeURLError("URL is empty")
    url = url.strip()
    if len(url) > 2048:
        raise UnsafeURLError("URL is too long")
    try:
        parsed = urlparse(url)
    except ValueError as exc:
        raise UnsafeURLError("URL is malformed") from exc
    if parsed.scheme.lower() not in {"http", "https"}:
        raise UnsafeURLError("Only http and https URLs are allowed")
    if parsed.username or parsed.password:
        raise UnsafeURLError("URLs with embedded credentials are not allowed")
    host = (parsed.hostname or "").lower().rstrip(".")
    if not host:
        raise UnsafeURLError("URL has no host")
    if host in BLOCKED_HOSTNAMES or host.endswith(".localhost") or host.endswith(".internal") or host.endswith(".local"):
        raise UnsafeURLError("Local and internal hostnames are blocked")
    # IP literal? (UnsafeURLError is a ValueError subclass, so check outside the parse try-block.)
    literal_ip = None
    try:
        literal_ip = ipaddress.ip_address(host.strip("[]"))
    except ValueError:
        literal_ip = None
    if literal_ip is not None and not _ip_is_public(literal_ip):
        raise UnsafeURLError("Private, loopback and reserved IP addresses are blocked")
    if resolve_dns:
        try:
            infos = socket.getaddrinfo(host, parsed.port or (443 if parsed.scheme == "https" else 80), proto=socket.IPPROTO_TCP)
        except socket.gaierror as exc:
            raise UnsafeURLError("Host could not be resolved") from exc
        if not infos:
            raise UnsafeURLError("Host could not be resolved")
        for info in infos:
            ip_str = info[4][0]
            try:
                ip = ipaddress.ip_address(ip_str)
            except ValueError:
                continue
            if not _ip_is_public(ip):
                raise UnsafeURLError("Host resolves to a non-public IP address")
    return url


def _ip_is_public(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return not (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_reserved
        or ip.is_multicast
        or ip.is_unspecified
        or (isinstance(ip, ipaddress.IPv4Address) and ip.exploded.startswith("169.254."))
        or (isinstance(ip, ipaddress.IPv4Address) and ip.exploded.startswith("100.64."))
    )


def normalize_url(url: str) -> str:
    try:
        p = urlparse(url.strip())
        host = (p.hostname or "").lower()
        if host.startswith("www."):
            host = host[4:]
        path = p.path.rstrip("/") or "/"
        query = f"?{p.query}" if p.query else ""
        return f"{p.scheme.lower()}://{host}{path}{query}"
    except Exception:
        return url.strip().lower()
