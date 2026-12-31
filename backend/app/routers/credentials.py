"""Personal API Integrations routes: per-user provider credentials and usage.

Every route requires a signed-in user (guests get 403) and only reads or changes
rows that belong to that user. Full keys are never returned.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import get_current_user
from ..errors import ForbiddenError, NotFoundError, ValidationAppError
from ..models import User, UserCredential
from ..schemas import CredentialSaveRequest, CredentialTestRequest
from ..services.credentials import (
    PROVIDER_SPECS,
    PROVIDERS_BY_ID,
    CredentialEncryptionError,
    credential_public,
    decrypt_key,
    encryption_configured,
    encrypt_key,
    get_owned_credential,
    list_owned_credentials,
    mask_key,
    record_usage,
    scrub,
    test_connection,
    usage_summary,
)

router = APIRouter(prefix="/api/credentials", tags=["credentials"])


def _signed_in_user(user: User = Depends(get_current_user)) -> User:
    if user.role == "guest":
        raise ForbiddenError("Sign in to manage API integrations")
    return user


def _spec_public(spec: dict, connection: Optional[dict]) -> dict:
    return {
        "id": spec["id"],
        "name": spec["name"],
        "group": spec["group"],
        "description": spec["description"],
        "requires_account_id": spec["requires_account_id"],
        "models": spec["models"],
        "adapter": spec["adapter"],
        "connection": connection,
    }


@router.get("/providers")
def providers(user: User = Depends(_signed_in_user), db: Session = Depends(get_db)):
    owned = list_owned_credentials(db, user.id)
    return {
        "providers": [_spec_public(spec, credential_public(owned[spec["id"]]) if spec["id"] in owned else None) for spec in PROVIDER_SPECS],
        "encryption_configured": encryption_configured(),
    }


@router.get("/usage")
def usage(user: User = Depends(_signed_in_user), db: Session = Depends(get_db)):
    return {"usage": usage_summary(db, user.id)}


@router.post("/providers/{provider}/test")
async def test_provider(
    provider: str,
    payload: CredentialTestRequest,
    user: User = Depends(_signed_in_user),
    db: Session = Depends(get_db),
):
    spec = PROVIDERS_BY_ID.get(provider)
    if spec is None:
        raise NotFoundError("Unknown provider")
    if not encryption_configured():
        raise CredentialEncryptionError()
    row = get_owned_credential(db, user.id, provider)
    submitted_key = (payload.api_key or "").strip()
    using_saved = not submitted_key
    if using_saved:
        if row is None:
            raise ValidationAppError("Enter an API key first.")
        try:
            api_key = decrypt_key(row.encrypted_key)
        except CredentialEncryptionError:
            raise
    else:
        api_key = submitted_key
    account_id = (payload.account_id or "").strip() or (row.account_id if row else None)
    model = (payload.model or "").strip() or (row.model if row else None) or (spec["models"][0] if spec["models"] else None)
    if spec["requires_account_id"] and not (account_id or "").strip():
        raise ValidationAppError("Account ID is required for Cloudflare Workers AI.")
    ok, message = await test_connection(provider, api_key, account_id=account_id, model=model)
    message = scrub(message, api_key)
    now = datetime.now(timezone.utc)
    if using_saved and row is not None:
        row.status = "connected" if ok else "failed"
        row.last_error = None if ok else message
        row.last_tested_at = now
        db.commit()
    record_usage(user.id, provider, model or "", "personal", "success" if ok else "failed")
    return {"ok": ok, "message": message, "status": "connected" if ok else "failed"}


@router.put("/providers/{provider}")
def save_provider(
    provider: str,
    payload: CredentialSaveRequest,
    user: User = Depends(_signed_in_user),
    db: Session = Depends(get_db),
):
    spec = PROVIDERS_BY_ID.get(provider)
    if spec is None:
        raise NotFoundError("Unknown provider")
    row = get_owned_credential(db, user.id, provider)
    submitted_key = (payload.api_key or "").strip()
    if submitted_key:
        try:
            encrypted = encrypt_key(submitted_key)
        except CredentialEncryptionError:
            raise
        except ValueError as exc:
            raise ValidationAppError(str(exc)) from exc
        mask = mask_key(submitted_key)
    elif row is not None:
        encrypted = row.encrypted_key
        mask = row.key_mask
    else:
        raise ValidationAppError("API key is required.")

    account_id = (payload.account_id or "").strip() if payload.account_id is not None else (row.account_id if row else None)
    account_id = (account_id or "").strip() or None
    if spec["requires_account_id"]:
        if not account_id:
            raise ValidationAppError("Account ID is required for Cloudflare Workers AI.")
    else:
        account_id = None

    model = (payload.model or "").strip() if payload.model is not None else (row.model if row else None)
    model = model or None

    if row is None:
        row = UserCredential(user_id=user.id, provider=provider)
        db.add(row)
    row.encrypted_key = encrypted
    row.key_mask = mask
    row.account_id = account_id
    row.model = model
    row.status = "connected"
    row.last_error = None
    db.commit()
    db.refresh(row)
    return {"provider": credential_public(row), "message": "Connection saved."}


@router.delete("/providers/{provider}")
def disconnect_provider(provider: str, user: User = Depends(_signed_in_user), db: Session = Depends(get_db)):
    if provider not in PROVIDERS_BY_ID:
        raise NotFoundError("Unknown provider")
    row = get_owned_credential(db, user.id, provider)
    if row is not None:
        db.delete(row)
        db.commit()
    return {"provider": provider, "disconnected": True}
