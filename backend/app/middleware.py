"""ASGI middleware: request size limit, security headers, per-user/IP rate limiting."""
from __future__ import annotations

import json
import threading
import time
from collections import defaultdict, deque

from .config import get_settings
from .security import decode_token


def _json_response(status: int, payload: dict, extra_headers: dict[str, str] | None = None) -> tuple[dict, dict]:
    body = json.dumps(payload).encode("utf-8")
    headers = [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())]
    for k, v in (extra_headers or {}).items():
        headers.append((k.lower().encode(), str(v).encode()))
    return {"type": "http.response.start", "status": status, "headers": headers}, {"type": "http.response.body", "body": body}


class BodySizeLimitMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        max_bytes = get_settings().max_request_bytes
        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope.get("headers", [])}
        cl = headers.get("content-length")
        if cl:
            try:
                if int(cl) > max_bytes:
                    start, body = _json_response(413, {"error": {"code": "payload_too_large", "message": "Request body is too large"}})
                    await send(start)
                    await send(body)
                    return
            except ValueError:
                pass
        method = scope.get("method", "GET").upper()
        if method not in ("POST", "PUT", "PATCH", "DELETE"):
            await self.app(scope, receive, send)
            return
        received = 0
        chunks: list[bytes] = []
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            if message["type"] != "http.request":
                continue
            chunk = message.get("body", b"") or b""
            received += len(chunk)
            if received > max_bytes:
                start, body = _json_response(413, {"error": {"code": "payload_too_large", "message": "Request body is too large"}})
                await send(start)
                await send(body)
                return
            chunks.append(chunk)
            if not message.get("more_body", False):
                break
        full_body = b"".join(chunks)
        sent = False

        async def replay():
            nonlocal sent
            if not sent:
                sent = True
                return {"type": "http.request", "body": full_body, "more_body": False}
            return await receive()

        await self.app(scope, replay, send)


class SecurityHeadersMiddleware:
    def __init__(self, app):
        self.app = app
        self.csp = (
            "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data: https:; font-src 'self' data:; connect-src 'self'; "
            "frame-ancestors 'none'; base-uri 'self'; form-action 'self'"
        )

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_wrapper(message):
            if message["type"] == "http.response.start":
                headers = list(message.get("headers", []))
                existing = {k.decode("latin-1").lower() for k, _ in headers}
                additions = {
                    "x-content-type-options": "nosniff",
                    "x-frame-options": "DENY",
                    "referrer-policy": "no-referrer",
                    "permissions-policy": "camera=(), microphone=(), geolocation=()",
                    "content-security-policy": self.csp,
                }
                if scope.get("path", "").startswith("/api/"):
                    additions["cache-control"] = "no-store"
                # Do not add CSP to export downloads or mermaid docs? Static SPA needs it; API JSON is fine.
                for k, v in additions.items():
                    if k not in existing:
                        headers.append((k.encode(), v.encode()))
                message = {**message, "headers": headers}
            await send(message)

        await self.app(scope, receive, send_wrapper)


class SlidingWindowLimiter:
    def __init__(self):
        self._hits: dict[str, deque] = defaultdict(deque)
        self._lock = threading.Lock()

    def allow(self, key: str, limit: int, window_seconds: float = 60.0, now: float | None = None) -> tuple[bool, float]:
        now = now or time.monotonic()
        with self._lock:
            dq = self._hits[key]
            cutoff = now - window_seconds
            while dq and dq[0] <= cutoff:
                dq.popleft()
            if len(dq) >= limit:
                retry_after = max(0.0, window_seconds - (now - dq[0])) if dq else window_seconds
                return False, retry_after
            dq.append(now)
            if len(self._hits) > 5000:
                for k in list(self._hits.keys()):
                    if not self._hits[k]:
                        del self._hits[k]
            return True, 0.0

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


user_rate_limiter = SlidingWindowLimiter()


class UserRateLimitMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        path = scope.get("path", "")
        method = scope.get("method", "GET").upper()
        if not path.startswith("/api/") or method == "OPTIONS":
            await self.app(scope, receive, send)
            return
        settings = get_settings()
        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope.get("headers", [])}
        key = None
        auth = headers.get("authorization", "")
        if auth.lower().startswith("bearer "):
            payload = decode_token(auth.split(" ", 1)[1].strip())
            if payload and payload.get("uid") is not None:
                key = f"user:{payload['uid']}"
        if key is None:
            client = scope.get("client") or ("unknown", 0)
            key = f"ip:{client[0]}"
        is_auth = path.startswith("/api/auth/login") or path.startswith("/api/auth/register")
        limit = settings.auth_rate_limit_per_min if is_auth else settings.user_rate_limit_per_min
        allowed, retry_after = user_rate_limiter.allow(f"{'auth' if is_auth else 'api'}:{key}", limit, 60.0)
        if not allowed:
            start, body = _json_response(
                429,
                {"error": {"code": "rate_limited", "message": "Too many requests. Please slow down and try again shortly."}},
                {"Retry-After": str(int(retry_after) + 1)},
            )
            await send(start)
            await send(body)
            return
        await self.app(scope, receive, send)
