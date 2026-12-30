"""Authentication routes."""
from __future__ import annotations

import re

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..db import get_db
from ..deps import get_current_user
from ..errors import AuthError, ConflictError, ValidationAppError
from ..models import User
from ..schemas import LoginRequest, RegisterRequest
from ..security import create_token, hash_password, verify_password
from ..services.views import user_public

router = APIRouter(prefix="/api/auth", tags=["auth"])

EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$")


@router.post("/register", status_code=201)
def register(payload: RegisterRequest, db: Session = Depends(get_db)):
    email = payload.email.strip().lower()
    if not EMAIL_RE.match(email):
        raise ValidationAppError("Enter a valid email address")
    if len(payload.password) < 8 or payload.password.lower() in {"password", "12345678", "qwertyui"}:
        raise ValidationAppError("Password must be at least 8 characters and not a common password")
    if db.scalar(select(User).where(func.lower(User.email) == email)) is not None:
        raise ConflictError("An account with this email already exists")
    user_count = db.scalar(select(func.count(User.id))) or 0
    settings = get_settings()
    role = "admin" if (user_count == 0 or email in settings.admin_emails) else "user"
    user = User(email=email, name=(payload.name or "").strip()[:120] or email.split("@")[0], password_hash=hash_password(payload.password), role=role)
    db.add(user)
    db.commit()
    db.refresh(user)
    return {"token": create_token(user.id, user.role), "user": user_public(user)}


@router.post("/login")
def login(payload: LoginRequest, db: Session = Depends(get_db)):
    email = payload.email.strip().lower()
    user = db.scalar(select(User).where(func.lower(User.email) == email))
    # Constant-work check even when the user does not exist.
    stored = user.password_hash if user is not None else "pbkdf2_sha256$260000$00$00"
    ok = verify_password(payload.password, stored)
    if user is None or not ok:
        raise AuthError("Invalid email or password")
    return {"token": create_token(user.id, user.role), "user": user_public(user)}


@router.get("/me")
def me(user: User = Depends(get_current_user)):
    return {"user": user_public(user)}
