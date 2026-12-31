"""NOVARYX FastAPI application entry point."""
from __future__ import annotations

import logging
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from .config import PROJECT_ROOT, get_settings
from .db import run_migrations
from .errors import AppError
from .middleware import BodySizeLimitMiddleware, SecurityHeadersMiddleware, UserRateLimitMiddleware
from .routers import auth, control, credentials, projects, settings as settings_router, workspace
from .security import redact_text
from .seed import seed_providers

logger = logging.getLogger("novaryx")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

DIST_DIR = (PROJECT_ROOT / "frontend" / "dist").resolve()

STATUS_CODES = {
    400: "bad_request",
    401: "unauthorized",
    403: "forbidden",
    404: "not_found",
    405: "method_not_allowed",
    409: "conflict",
    413: "payload_too_large",
    422: "validation_error",
    429: "rate_limited",
    500: "internal_error",
    503: "service_unavailable",
}


def _error(status: int, code: str, message: str, headers: dict | None = None, details=None) -> JSONResponse:
    payload: dict = {"error": {"code": code, "message": message}}
    if details is not None:
        payload["error"]["details"] = details
    return JSONResponse(status_code=status, content=payload, headers=headers)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    settings = get_settings()
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    run_migrations()
    seed_providers()
    logger.info("NOVARYX started (mock_mode=%s, free_only=%s)", settings.mock_mode, settings.free_only_mode)
    yield


app = FastAPI(
    title="NOVARYX — Multi-Agent AI Blueprint Architect",
    version="1.0.0",
    docs_url="/api/docs",
    redoc_url=None,
    openapi_url="/api/openapi.json",
    lifespan=lifespan,
)

# Middleware (last added = outermost)
app.add_middleware(UserRateLimitMiddleware)
app.add_middleware(SecurityHeadersMiddleware)
app.add_middleware(BodySizeLimitMiddleware)
DEFAULT_CORS_ORIGINS = "http://localhost:5173,http://127.0.0.1:5173,https://novaryx.farhanv2w3.workers.dev"
allowed_origins = [o.strip() for o in os.environ.get("CORS_ORIGINS", DEFAULT_CORS_ORIGINS).split(",") if o.strip()]
app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_credentials=False,
    allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
)


# ------------------------------------------------------------------ error handlers
@app.exception_handler(AppError)
async def app_error_handler(_request: Request, exc: AppError):
    return _error(exc.status_code, exc.code, exc.message)


@app.exception_handler(RequestValidationError)
async def validation_error_handler(_request: Request, exc: RequestValidationError):
    details = []
    for err in exc.errors()[:20]:
        details.append({"loc": [str(p) for p in err.get("loc", [])], "msg": redact_text(str(err.get("msg", "Invalid value")), 200), "type": str(err.get("type", "value_error"))})
    return _error(422, "validation_error", "Invalid request data", details=details)


@app.exception_handler(StarletteHTTPException)
async def http_exception_handler(_request: Request, exc: StarletteHTTPException):
    status = exc.status_code
    code = STATUS_CODES.get(status, "http_error")
    message = exc.detail if isinstance(exc.detail, str) and status < 500 else ("Not found" if status == 404 else "Request failed")
    headers = getattr(exc, "headers", None)
    if status == 401:
        headers = {**(headers or {}), "WWW-Authenticate": "Bearer"}
    return _error(status, code, message, headers=headers)


@app.exception_handler(Exception)
async def unhandled_exception_handler(_request: Request, exc: Exception):
    logger.error("Unhandled error: %s", redact_text(f"{type(exc).__name__}: {exc}", 800))
    return _error(500, "internal_error", "An unexpected error occurred. Please try again later.")


# ------------------------------------------------------------------ routes
@app.get("/api/health")
def health():
    return {"status": "ok", "service": "NOVARYX"}


app.include_router(auth.router)
app.include_router(projects.router)
app.include_router(workspace.router)
app.include_router(control.router)
app.include_router(settings_router.router)
app.include_router(credentials.router)


# ------------------------------------------------------------------ static SPA
@app.get("/{full_path:path}", include_in_schema=False)
async def serve_spa(full_path: str):
    if full_path == "api" or full_path.startswith("api/"):
        return _error(404, "not_found", "Not found")
    if DIST_DIR.exists():
        index = DIST_DIR / "index.html"
        if full_path:
            candidate = (DIST_DIR / full_path).resolve()
            try:
                candidate.relative_to(DIST_DIR)
                if candidate.is_file():
                    return FileResponse(candidate)
            except ValueError:
                pass
        if index.is_file():
            return FileResponse(index)
    return JSONResponse(
        {
            "name": "NOVARYX",
            "status": "ok",
            "message": "API is running. Build the frontend (cd frontend && npm run build) to serve the UI.",
            "docs": "/api/docs",
        }
    )
