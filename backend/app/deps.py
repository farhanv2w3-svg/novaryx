"""FastAPI dependencies: authentication, authorization and ownership helpers."""
from __future__ import annotations

from typing import Optional

from fastapi import Depends, Header
from sqlalchemy.orm import Session

from .db import get_db
from .errors import AuthError, ForbiddenError, NotFoundError
from .models import Project, User
from .security import decode_token


def get_current_user(authorization: Optional[str] = Header(default=None), db: Session = Depends(get_db)) -> User:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise AuthError("Authentication required")
    token = authorization.split(" ", 1)[1].strip()
    payload = decode_token(token)
    if not payload or "uid" not in payload:
        raise AuthError("Invalid or expired token")
    user = db.get(User, int(payload["uid"]))
    if user is None:
        raise AuthError("Invalid or expired token")
    return user


def require_admin(user: User = Depends(get_current_user)) -> User:
    if user.role != "admin":
        raise ForbiddenError("Administrator access required")
    return user


def get_owned_project(project_id: int, user: User, db: Session) -> Project:
    project = db.get(Project, project_id)
    if project is None or project.user_id != user.id:
        # Same response for missing and foreign projects: do not leak existence.
        raise NotFoundError("Project not found")
    return project
