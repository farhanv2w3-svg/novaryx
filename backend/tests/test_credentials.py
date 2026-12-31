"""Personal API Integrations (BYOK) tests: access control, encryption, lifecycle and routing."""
from __future__ import annotations

import asyncio
import sqlite3

import pytest

from conftest import LONG_PROMPT, create_project, register

from app.config import get_settings
from app.db import session_scope
from app.llm.providers import ProviderResponse
from app.llm.router import LLMRouter
from app.llm.errors import NoProviderAvailableError
from app.models import Project, ProviderUsageEvent
from app.rate_limit.manager import get_rate_limit_manager
from app.services.credentials import decrypt_key


def _db_path() -> str:
    return str(get_settings().db_path)


def _sql(statement: str, params: tuple = ()) -> list[tuple]:
    conn = sqlite3.connect(_db_path(), timeout=10)
    try:
        rows = conn.execute(statement, params).fetchall()
        conn.commit()
        return rows
    finally:
        conn.close()


def guest_headers(client) -> dict:
    res = client.post("/api/auth/guest")
    assert res.status_code == 201, res.text
    return {"Authorization": f"Bearer {res.json()['token']}"}


def user_id(client, headers: dict) -> int:
    res = client.get("/api/auth/me", headers=headers)
    assert res.status_code == 200, res.text
    return res.json()["user"]["id"]


def test_guest_and_anonymous_cannot_reach_credential_endpoints_and_guest_creates_blueprint(client):
    # No token at all: authentication is required.
    assert client.get("/api/credentials/providers").status_code == 401
    assert client.get("/api/credentials/usage").status_code == 401
    assert client.put("/api/credentials/providers/gemini", json={"api_key": "x"}).status_code == 401

    guest = guest_headers(client)
    assert client.get("/api/credentials/providers", headers=guest).status_code == 403
    assert client.get("/api/credentials/usage", headers=guest).status_code == 403
    assert client.post("/api/credentials/providers/gemini/test", json={"api_key": "x"}, headers=guest).status_code == 403
    assert client.put("/api/credentials/providers/gemini", json={"api_key": "x"}, headers=guest).status_code == 403
    assert client.delete("/api/credentials/providers/gemini", headers=guest).status_code == 403

    # Anonymous blueprint generation stays open and unchanged.
    project = create_project(client, guest)
    assert project["stage"] == "ready"
    res = client.post(f"/api/projects/{project['id']}/generate", headers=guest)
    assert res.status_code == 202, res.text
    detail = client.get(f"/api/projects/{project['id']}", headers=guest).json()
    assert detail["stage"] == "completed"


def test_user_can_test_before_save_save_replace_and_disconnect(client, monkeypatch):
    headers = register(client, "alice@example.com", name="Alice")
    seen: list[str] = []

    async def fake_test(provider, api_key, *, account_id=None, model=None):
        seen.append(api_key)
        return True, f"Connection successful with {provider} ({model})."

    monkeypatch.setattr("app.routers.credentials.test_connection", fake_test)
    secret_key = "tvly-super-secret-personal-key-1234"

    # Test before saving: works and stores nothing.
    res = client.post("/api/credentials/providers/tavily/test", json={"api_key": secret_key}, headers=headers)
    assert res.status_code == 200, res.text
    assert res.json()["ok"] is True
    assert seen == [secret_key]
    assert secret_key not in res.text
    assert _sql("SELECT COUNT(*) FROM user_credentials")[0][0] == 0

    # Save the key.
    res = client.put("/api/credentials/providers/tavily", json={"api_key": secret_key}, headers=headers)
    assert res.status_code == 200, res.text
    saved = res.json()["provider"]
    assert saved["mask"].endswith("1234")
    assert saved["status"] == "connected"
    assert secret_key not in res.text
    assert saved["mask"] != secret_key

    # Database stores only encrypted bytes, no plaintext.
    rows = _sql("SELECT encrypted_key, key_mask, account_id, model FROM user_credentials")
    assert len(rows) == 1
    encrypted, mask, _, _ = rows[0]
    assert encrypted != secret_key
    assert secret_key not in encrypted
    assert decrypt_key(encrypted) == secret_key
    assert mask.endswith("1234")

    # Listing returns only the mask.
    listing = client.get("/api/credentials/providers", headers=headers)
    assert listing.status_code == 200
    assert secret_key not in listing.text
    gemini = next(p for p in listing.json()["providers"] if p["id"] == "gemini")
    tavily = next(p for p in listing.json()["providers"] if p["id"] == "tavily")
    assert gemini["connection"] is None
    assert tavily["connection"]["connected"] is True
    assert tavily["connection"]["mask"] == mask

    # Test the saved key without sending it again.
    seen.clear()
    res = client.post("/api/credentials/providers/tavily/test", json={}, headers=headers)
    assert res.status_code == 200
    assert res.json()["ok"] is True
    assert seen == [secret_key]

    # Replace the key.
    new_key = "tvly-replacement-key-9999"
    res = client.put("/api/credentials/providers/tavily", json={"api_key": new_key}, headers=headers)
    assert res.status_code == 200
    assert res.json()["provider"]["mask"].endswith("9999")
    assert new_key not in res.text
    row = _sql("SELECT encrypted_key FROM user_credentials")[0]
    assert decrypt_key(row[0]) == new_key
    assert secret_key not in row[0]

    # Disconnect removes the credential.
    res = client.delete("/api/credentials/providers/tavily", headers=headers)
    assert res.status_code == 200
    assert _sql("SELECT COUNT(*) FROM user_credentials")[0][0] == 0
    listing = client.get("/api/credentials/providers", headers=headers).json()
    tavily = next(p for p in listing["providers"] if p["id"] == "tavily")
    assert tavily["connection"] is None


def test_cloudflare_requires_account_id_and_stores_it(client, monkeypatch):
    headers = register(client, "cf@example.com", name="CF")

    async def fake_test(provider, api_key, *, account_id=None, model=None):
        assert provider == "cloudflare"
        assert account_id == "acct-123456"
        return True, "ok"

    monkeypatch.setattr("app.routers.credentials.test_connection", fake_test)
    body = {"api_key": "cf-secret-token-7777"}
    assert client.put("/api/credentials/providers/cloudflare", json=body, headers=headers).status_code == 422
    res = client.put("/api/credentials/providers/cloudflare", json={**body, "account_id": "acct-123456"}, headers=headers)
    assert res.status_code == 200, res.text
    assert res.json()["provider"]["account_id"] == "acct-123456"
    assert "cf-secret-token-7777" not in res.text
    res = client.post("/api/credentials/providers/cloudflare/test", json={}, headers=headers)
    assert res.status_code == 200 and res.json()["ok"] is True


def test_missing_encryption_key_fails_closed_with_no_plaintext_storage(client, monkeypatch):
    headers = register(client, "nokey@example.com", name="NoKey")
    monkeypatch.delenv("CREDENTIAL_ENCRYPTION_KEY", raising=False)
    secret = "gsk-should-never-be-stored-plaintext-4321"
    res = client.put("/api/credentials/providers/groq", json={"api_key": secret}, headers=headers)
    assert res.status_code == 503
    assert "CREDENTIAL_ENCRYPTION_KEY" in res.json()["error"]["message"]
    assert _sql("SELECT COUNT(*) FROM user_credentials")[0][0] == 0

    res = client.post("/api/credentials/providers/groq/test", json={"api_key": secret}, headers=headers)
    assert res.status_code == 503
    assert secret not in res.text

    listing = client.get("/api/credentials/providers", headers=headers)
    assert listing.status_code == 200
    assert listing.json()["encryption_configured"] is False
    assert secret not in listing.text


def test_user_a_cannot_read_use_or_overwrite_user_b_keys(client, monkeypatch):
    a = register(client, "a@example.com", name="A")
    b = register(client, "b@example.com", name="B")
    key_a = "AIza-user-a-secret-key-1111"
    key_b = "AIza-user-b-secret-key-2222"

    assert client.put("/api/credentials/providers/gemini", json={"api_key": key_a}, headers=a).status_code == 200
    # B sees no connection and cannot receive A's mask.
    listing_b = client.get("/api/credentials/providers", headers=b)
    assert listing_b.status_code == 200
    assert "1111" not in listing_b.text
    gem_b = next(p for p in listing_b.json()["providers"] if p["id"] == "gemini")
    assert gem_b["connection"] is None

    # B saves its own key; A's row is untouched.
    assert client.put("/api/credentials/providers/gemini", json={"api_key": key_b}, headers=b).status_code == 200
    id_a = user_id(client, a)
    id_b = user_id(client, b)
    by_user = dict(_sql("SELECT user_id, encrypted_key FROM user_credentials"))
    assert set(by_user.keys()) == {id_a, id_b}
    assert decrypt_key(by_user[id_a]) == key_a
    assert decrypt_key(by_user[id_b]) == key_b

    # A's test uses A's key, B's test uses B's key.
    seen: list[str] = []

    async def fake_test(provider, api_key, *, account_id=None, model=None):
        seen.append(api_key)
        return True, "ok"

    monkeypatch.setattr("app.routers.credentials.test_connection", fake_test)
    assert client.post("/api/credentials/providers/gemini/test", json={}, headers=a).status_code == 200
    assert client.post("/api/credentials/providers/gemini/test", json={}, headers=b).status_code == 200
    assert seen == [key_a, key_b]

    # B disconnects only its own key.
    assert client.delete("/api/credentials/providers/gemini", headers=b).status_code == 200
    remaining = _sql("SELECT user_id FROM user_credentials")
    assert remaining == [(id_a,)]
    listing_a = client.get("/api/credentials/providers", headers=a).json()
    assert next(p for p in listing_a["providers"] if p["id"] == "gemini")["connection"]["connected"] is True


def _make_project(user_id_value: int, title: str) -> int:
    with session_scope() as session:
        project = Project(user_id=user_id_value, title=title, initial_prompt=LONG_PROMPT, domain=["E"], project_type="idea", stage="ready")
        session.add(project)
        session.flush()
        return project.id


def test_personal_key_is_used_for_owner_request_and_never_for_others(client, monkeypatch):
    a = register(client, "owner-a@example.com", name="A")
    b = register(client, "owner-b@example.com", name="B")
    guest = guest_headers(client)
    id_a, id_b, id_guest = user_id(client, a), user_id(client, b), user_id(client, guest)

    key_a = "AIza-personal-a-key-aaaa"
    res = client.put("/api/credentials/providers/gemini", json={"api_key": key_a, "model": "gemini-2.5-flash"}, headers=a)
    assert res.status_code == 200, res.text

    project_a = _make_project(id_a, "A project")
    project_b = _make_project(id_b, "B project")
    project_guest = _make_project(id_guest, "Guest project")

    settings = get_settings()
    original_mock = settings.mock_mode
    settings.mock_mode = False
    calls: list[dict] = []

    async def fake_call(**kwargs):
        calls.append(dict(kwargs))
        return ProviderResponse(content='{"ok": true}', input_tokens=3, output_tokens=2)

    router = LLMRouter(limiter=get_rate_limit_manager(), call_provider=fake_call)
    try:
        # A has a personal Gemini key: it is chosen even though no platform key exists.
        res_a = asyncio.run(router.complete(group="orchestrator", agent="test", messages=[{"role": "user", "content": "hi"}], project_id=project_a, max_tokens=20, task="json"))
        assert res_a.provider == "gemini"
        assert calls[-1]["credential"] == {"api_key": key_a, "account_id": ""}
        assert calls[-1]["model"] == "gemini-2.5-flash"

        # B has no personal key and no platform key: A's key is never used.
        calls_after_a = len(calls)
        with pytest.raises(NoProviderAvailableError):
            asyncio.run(router.complete(group="orchestrator", agent="test", messages=[{"role": "user", "content": "hi"}], project_id=project_b, max_tokens=20, task="json"))
        assert len(calls) == calls_after_a, "B must not reach any provider with A's personal key"
        assert all(c.get("credential", {}).get("api_key") != key_a for c in calls[calls_after_a:])

        # Platform key still works for B and for the guest, with no personal credential.
        monkeypatch.setenv("GEMINI_API_KEY", "platform-gemini-key")
        before = len(calls)
        res_b = asyncio.run(router.complete(group="orchestrator", agent="test", messages=[{"role": "user", "content": "hi"}], project_id=project_b, max_tokens=20, task="json"))
        assert res_b.provider == "gemini"
        assert len(calls) == before + 1
        assert "credential" not in calls[-1]

        before = len(calls)
        res_guest = asyncio.run(router.complete(group="orchestrator", agent="test", messages=[{"role": "user", "content": "hi"}], project_id=project_guest, max_tokens=20, task="json"))
        assert res_guest.provider == "gemini"
        assert "credential" not in calls[-1]
        assert len(calls) == before + 1
    finally:
        settings.mock_mode = original_mock

    # Usage view records personal and platform requests separately, only for signed-in owners.
    with session_scope() as session:
        events = list(session.query(ProviderUsageEvent).order_by(ProviderUsageEvent.id))
    a_events = [e for e in events if e.user_id == id_a]
    b_events = [e for e in events if e.user_id == id_b]
    guest_events = [e for e in events if e.user_id == id_guest]
    assert a_events and all(e.key_source == "personal" and e.model == "gemini-2.5-flash" for e in a_events)
    assert b_events and all(e.key_source == "platform" for e in b_events)
    assert guest_events == []

    usage_a = client.get("/api/credentials/usage", headers=a).json()["usage"]
    row = next(u for u in usage_a if u["provider"] == "gemini")
    assert row["key_source"] == "personal" and row["request_count"] >= 1 and row["total_tokens"] >= 5
    assert row["last_success_at"] is not None
    usage_b = client.get("/api/credentials/usage", headers=b).json()["usage"]
    assert all(u["key_source"] == "platform" for u in usage_b)
    # Usage is per user: B never sees A's personal row.
    assert all(u["key_source"] != "personal" for u in usage_b)


def test_research_personal_key_is_used_first_and_only_for_owner(client, monkeypatch):
    a = register(client, "ra@example.com", name="RA")
    b = register(client, "rb@example.com", name="RB")
    id_a, id_b = user_id(client, a), user_id(client, b)
    key_a = "tvly-research-personal-key-5555"
    assert client.put("/api/credentials/providers/tavily", json={"api_key": key_a}, headers=a).status_code == 200

    from app.research.tools import ResearchTools, SearchResult

    seen: list[str] = []

    async def fake_tavily(self, query, max_results, today, key=None):
        seen.append(key)
        return [SearchResult("https://93.184.216.34/docs", "Docs", "content", "tavily", today, source_type="official")]

    monkeypatch.setattr(ResearchTools, "_tavily_search", fake_tavily)
    settings = get_settings()
    original_mock, original_no_key = settings.mock_mode, settings.mock_research_when_no_key
    settings.mock_mode = False
    settings.mock_research_when_no_key = False
    try:
        # A uses the personal key, even when a platform key exists.
        monkeypatch.setenv("TAVILY_API_KEY", "platform-tavily-key")
        tools_a = ResearchTools(user_id=id_a)
        results = asyncio.run(tools_a.search("q", 1))
        assert results and seen[-1] == key_a

        # B has no personal key, so it uses the platform key.
        seen_after_a = len(seen)
        tools_b = ResearchTools(user_id=id_b)
        results_b = asyncio.run(tools_b.search("q", 1))
        assert results_b and seen[seen_after_a:] == ["platform-tavily-key"]

        # With no platform key, B cannot use A's key.
        monkeypatch.delenv("TAVILY_API_KEY", raising=False)
        seen_before_b2 = len(seen)
        tools_b2 = ResearchTools(user_id=id_b)
        with pytest.raises(Exception):
            asyncio.run(tools_b2.search("q", 1))
        assert seen[seen_before_b2:] == []
        assert all(k != key_a for k in seen[seen_after_a:])
    finally:
        settings.mock_mode = original_mock
        settings.mock_research_when_no_key = original_no_key


def test_admin_control_centre_still_works_with_credentials_feature(client):
    admin = register(client, "admin2@example.com", name="Admin")
    user = register(client, "member2@example.com", name="Member")
    assert client.get("/api/admin/overview", headers=user).status_code == 403
    overview = client.get("/api/admin/overview", headers=admin)
    assert overview.status_code == 200
    assert "providers" in overview.json() and "routing" in overview.json()
