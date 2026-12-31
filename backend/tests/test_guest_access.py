"""Guest access tests: open the agent without login, full flow signed out, history, claim on sign-in."""
from __future__ import annotations

from conftest import LONG_PROMPT, generate, make_ready_project, register

from app.db import session_scope
from app.models import User


def guest_headers(client) -> dict:
    res = client.post("/api/auth/guest")
    assert res.status_code == 201, res.text
    body = res.json()
    assert body["user"]["role"] == "guest"
    return {"Authorization": f"Bearer {body['token']}"}


def test_site_opens_without_login_and_guest_is_not_admin(client):
    # Health is public, so the site can open with no account.
    assert client.get("/api/health").status_code == 200

    headers = guest_headers(client)
    # A guest session can open its own workspace immediately.
    res = client.get("/api/projects", headers=headers)
    assert res.status_code == 200, res.text
    assert res.json()["projects"] == []

    # Guests never get admin rights.
    assert client.get("/api/admin/overview", headers=headers).status_code == 403

    # The first real account still becomes the administrator.
    owner = register(client, email="first-real@example.com")
    assert client.get("/api/auth/me", headers=owner).json()["user"]["role"] == "admin"


def test_full_flow_works_signed_out(client):
    headers = guest_headers(client)

    # Create, generate, read every part of the workspace as a guest.
    project = make_ready_project(client, headers)
    pid = project["id"]
    final = generate(client, headers, pid)
    assert final["stage"] == "completed"
    assert final["validation_status"] == "passed"

    blueprint = client.get(f"/api/projects/{pid}/blueprint", headers=headers)
    assert blueprint.status_code == 200, blueprint.text
    assert blueprint.json()["markdown"].strip()
    assert client.get(f"/api/projects/{pid}/tasks", headers=headers).status_code == 200
    assert client.get(f"/api/projects/{pid}/research", headers=headers).status_code == 200
    assert client.get(f"/api/projects/{pid}/validation", headers=headers).status_code == 200
    assert client.get(f"/api/projects/{pid}/history", headers=headers).status_code == 200
    export = client.get(f"/api/projects/{pid}/export/blueprint.md", headers=headers)
    assert export.status_code == 200, export.text
    assert export.text.strip()


def test_history_lists_signed_out_blueprint_by_name_and_opens_it(client):
    headers = guest_headers(client)
    project = make_ready_project(client, headers)
    pid = project["id"]
    final = generate(client, headers, pid)
    assert final["stage"] == "completed"

    listed = client.get("/api/projects", headers=headers)
    assert listed.status_code == 200, listed.text
    items = listed.json()["projects"]
    assert len(items) == 1
    item = items[0]
    # The history list shows the blueprint name (the project title) and marks it as saved.
    assert item["has_blueprint"] is True
    assert item["title"] == final["title"]
    assert item["title"].strip()

    # Opening that entry returns the full readable blueprint.
    opened = client.get(f"/api/projects/{item['id']}/blueprint", headers=headers)
    assert opened.status_code == 200, opened.text
    data = opened.json()
    assert data["project_id"] == pid
    assert data["is_final"] is True
    assert data["markdown"].strip()


def test_sign_in_keeps_old_blueprints(client):
    guest = guest_headers(client)
    project = make_ready_project(client, guest)
    pid = project["id"]
    generate(client, guest, pid)

    owner = register(client, email="new-owner@example.com")
    res = client.post("/api/auth/claim-guest", json={"guest_token": guest["Authorization"].split(" ", 1)[1]}, headers=owner)
    assert res.status_code == 200, res.text
    assert res.json()["claimed"] == 1

    # The blueprint is now in the account.
    mine = client.get("/api/projects", headers=owner)
    assert mine.status_code == 200, mine.text
    items = mine.json()["projects"]
    assert [p["id"] for p in items] == [pid]
    assert items[0]["has_blueprint"] is True
    assert client.get(f"/api/projects/{pid}/blueprint", headers=owner).status_code == 200

    # The old guest token no longer works and the guest user is gone.
    assert client.get(f"/api/projects/{pid}", headers=guest).status_code == 401
    with session_scope() as session:
        assert session.query(User).filter(User.role == "guest").count() == 0

    # Claiming twice is harmless.
    again = client.post("/api/auth/claim-guest", json={"guest_token": guest["Authorization"].split(" ", 1)[1]}, headers=owner)
    assert again.status_code in (200, 401)
