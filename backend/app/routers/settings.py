"""User settings routes."""
from __future__ import annotations

import os

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from ..config import get_settings
from ..db import get_db
from ..deps import get_current_user
from ..errors import AuthError
from ..models import User
from ..schemas import PasswordChangeRequest, SettingsUpdateRequest
from ..security import hash_password, verify_password
from ..services.views import user_public

router = APIRouter(prefix="/api/settings", tags=["settings"])


def _system_info() -> dict:
    settings = get_settings()
    return {
        "mock_mode": settings.mock_mode,
        "free_only_mode": settings.free_only_mode,
        "max_revisions": settings.max_revisions,
        "max_followup_rounds": settings.max_followup_rounds,
        "user_rate_limit_per_min": settings.user_rate_limit_per_min,
        "auth_rate_limit_per_min": settings.auth_rate_limit_per_min,
        "max_request_bytes": settings.max_request_bytes,
        "llm_timeout_seconds": settings.llm_timeout_seconds,
        "research": {
            "mock_research_when_no_key": settings.mock_research_when_no_key,
            "tavily_configured": bool(os.environ.get("TAVILY_API_KEY", "").strip()),
            "exa_configured": bool(os.environ.get("EXA_API_KEY", "").strip()),
            "jina_configured": bool(os.environ.get("JINA_API_KEY", "").strip()),
            "firecrawl_configured": bool(os.environ.get("FIRECRAWL_API_KEY", "").strip()),
        },
    }


@router.get("")
def get_settings_info(user: User = Depends(get_current_user)):
    return {"user": user_public(user), "system": _system_info()}


@router.patch("")
def update_settings(payload: SettingsUpdateRequest, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    user.name = payload.name.strip()[:120]
    db.commit()
    db.refresh(user)
    return {"user": user_public(user)}


@router.post("/password")
def change_password(payload: PasswordChangeRequest, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if not verify_password(payload.current_password, user.password_hash):
        raise AuthError("Current password is incorrect")
    if len(payload.new_password) < 8:
        raise AuthError("New password must be at least 8 characters")
    user.password_hash = hash_password(payload.new_password)
    db.commit()
    return {"changed": True}
