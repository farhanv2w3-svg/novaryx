"""Task tracker, exports, critique guards and security tests."""
from __future__ import annotations

import copy
import json

from conftest import LONG_PROMPT, generate, make_ready_project, register

from app.llm.mock import mock_blueprint, mock_critique
from app.schemas import Blueprint, Brief, CritiqueFinding, CritiqueReport, RequirementCoverage
from app.security import UnsafeURLError, redact_text, validate_public_url


def _brief_dict(**overrides):
    brief = {
        "title": "Study Planner",
        "objective": "Help students plan study schedules",
        "problem_statement": "Students struggle to plan",
        "domain": ["E"],
        "target_users": ["Students"],
        "key_features": ["Personal dashboard with saved items", "Task and schedule tracking", "Progress overview and reminders"],
        "constraints": ["Free-tier hosting preferred"],
        "budget": "free-tier preferred",
        "existing_system": None,
        "success_criteria": ["Works end to end"],
        "assumptions": [],
        "original_requirements": ["Build a study planner"],
    }
    brief.update(overrides)
    return brief


def _baseline():
    brief = _brief_dict()
    bp = Blueprint.model_validate(mock_blueprint({"brief": brief, "revision": 0}))
    return Brief.model_validate(brief), bp


# ------------------------------------------------------------------ critique guards


def _blocking(report):
    return [f for f in report.findings if f.severity in ("critical", "major")]


def test_guards_pass_a_complete_blueprint():
    from app.agents.critique import guard_checks

    brief, bp = _baseline()
    findings = guard_checks(brief, bp, research=None) if False else guard_checks(brief, bp, _empty_research())
    assert [f for f in findings if f.severity in ("critical", "major")] == []


def _empty_research():
    from app.schemas import ResearchOutput

    return ResearchOutput(summary="", findings=[], gaps=[])


def test_guard_detects_missing_security_plan():
    from app.agents.critique import guard_checks

    brief, bp = _baseline()
    bp.security.threat_scenarios = []
    findings = guard_checks(brief, bp, _empty_research())
    assert any(f.category == "security" and f.severity == "major" and "threat" in f.explanation.lower() for f in findings)


def test_guard_detects_incomplete_stack():
    from app.agents.critique import guard_checks

    brief, bp = _baseline()
    bp.stack_selection = [s for s in bp.stack_selection if "backend" not in s.category.lower()]
    findings = guard_checks(brief, bp, _empty_research())
    assert any(f.category == "stack" and f.severity == "major" and "backend" in f.explanation.lower() for f in findings)


def test_guard_detects_missing_requirement():
    from app.agents.critique import guard_checks

    brief, bp = _baseline()
    brief.key_features.append("Quantum teleportation ledger for satellites")
    findings = guard_checks(brief, bp, _empty_research())
    assert any(f.category == "requirement_coverage" and f.severity == "major" and "Quantum teleportation" in f.explanation for f in findings)


def test_guard_detects_invalid_dependencies_self_dependency_and_cycles():
    from app.agents.critique import guard_checks

    brief, bp = _baseline()
    bp.task_sheet[1].dependencies.append("T-999")
    findings = guard_checks(brief, bp, _empty_research())
    assert any(f.severity == "critical" and "T-999" in f.explanation for f in findings)

    brief, bp = _baseline()
    bp.task_sheet[0].dependencies.append(bp.task_sheet[0].task_id)
    findings = guard_checks(brief, bp, _empty_research())
    assert any("depends on itself" in f.explanation for f in findings)

    brief, bp = _baseline()
    bp.task_sheet[0].dependencies = [bp.task_sheet[1].task_id]
    bp.task_sheet[1].dependencies = [bp.task_sheet[0].task_id]
    findings = guard_checks(brief, bp, _empty_research())
    assert any(f.severity == "critical" and "cycle" in f.explanation.lower() for f in findings)

    brief, bp = _baseline()
    bp.task_sheet[2].task_id = bp.task_sheet[1].task_id
    findings = guard_checks(brief, bp, _empty_research())
    assert any(f.severity == "critical" and "Duplicate task ID" in f.explanation for f in findings)


def test_guard_requires_agentic_design_for_domain_d():
    from app.agents.critique import guard_checks

    brief, bp = _baseline()
    brief.domain = ["D"]
    bp.agentic_design = None
    findings = guard_checks(brief, bp, _empty_research())
    assert any(f.category == "agentic_design" and f.severity == "critical" for f in findings)

    bp.agentic_design = Blueprint.model_validate(mock_blueprint({"brief": brief.model_dump(), "revision": 0})).agentic_design
    findings = guard_checks(brief, bp, _empty_research())
    assert not any(f.category == "agentic_design" for f in findings)


def test_combine_report_never_allows_fake_pass_or_minor_failure_blocking():
    from app.agents.critique import combine_report

    brief, bp = _baseline()
    research = _empty_research()
    major = CritiqueFinding(id="C1", severity="major", explanation="Missing requirement", required_correction="Add it")
    minor = CritiqueFinding(id="C1", severity="minor", explanation="Nice to improve", suggested_improvement="Polish docs")

    # Model says PASS but reports a major finding → must be FAIL.
    r = combine_report(brief, bp, research, CritiqueReport(decision="PASS", summary="ok", findings=[major]))
    assert r.decision == "FAIL" and "overridden" in r.summary.lower()

    # Model says FAIL with only minor findings → optional improvement must not block approval.
    r = combine_report(brief, bp, research, CritiqueReport(decision="FAIL", summary="minor only", findings=[minor]))
    assert r.decision == "PASS"

    # Model says PASS with a deterministic guard finding (empty API spec) → must be FAIL.
    bp.api.endpoints = []
    r = combine_report(brief, bp, research, CritiqueReport(decision="PASS", summary="ok", findings=[]))
    assert r.decision == "FAIL"
    assert any(f.category == "api" and f.severity == "critical" for f in r.findings)
    assert r.summary


def test_mock_critique_is_not_a_rubber_stamp():
    brief = _brief_dict()
    bp = mock_blueprint({"brief": brief, "revision": 0})
    first = mock_critique({"brief": brief, "blueprint": bp, "revision": 0})
    assert first["decision"] == "FAIL"
    assert any(f["severity"] in ("critical", "major") for f in first["findings"])
    revised = mock_blueprint({"brief": brief, "revision": 1, "previous_critique": first})
    second = mock_critique({"brief": brief, "blueprint": revised, "revision": 1})
    assert second["decision"] == "PASS"
    assert all(f["severity"] == "minor" for f in second["findings"])


# ------------------------------------------------------------------ tasks


def test_task_tracker_progress_persistence_reopen_and_dependencies(client):
    headers = register(client)
    project = make_ready_project(client, headers)
    pid = project["id"]
    generate(client, headers, pid)

    data = client.get(f"/api/projects/{pid}/tasks", headers=headers).json()
    tasks = data["tasks"]
    progress = data["progress"]
    total = len(tasks)
    assert total >= 10
    assert progress["total"] == total and progress["completed"] == 0 and progress["progress_percent"] == 0.0
    assert progress["phases"] and sum(p["total"] for p in progress["phases"]) == total

    ids = {t["task_id"] for t in tasks}
    t2 = next(t for t in tasks if t["task_id"] == "T-002")
    assert "T-001" in t2["dependencies"]
    assert t2["classification"] == 2 and t2["classification_label"] == "AI-assisted"
    assert all(dep in ids for t in tasks for dep in t["dependencies"])
    assert all(t["status"] == "not_started" for t in tasks), "the AI must never complete tasks by itself"

    # Complete one task with notes and a blocker.
    res = client.patch(f"/api/projects/{pid}/tasks/T-001", json={"status": "completed", "notes": "Repo ready", "blocker": ""}, headers=headers)
    assert res.status_code == 200
    p = res.json()["progress"]
    assert p["completed"] == 1
    assert p["progress_percent"] == round(1 / total * 100, 1)
    t1 = next(t for t in res.json()["tasks"] if t["task_id"] == "T-001")
    assert t1["notes"] == "Repo ready"

    # Blocked task + in-progress task.
    client.patch(f"/api/projects/{pid}/tasks/T-002", json={"status": "blocked", "blocker": "Waiting for DB hosting decision"}, headers=headers)
    client.patch(f"/api/projects/{pid}/tasks/T-003", json={"status": "needs_review", "notes": "Ready for security review"}, headers=headers)
    data = client.get(f"/api/projects/{pid}/tasks", headers=headers).json()
    p = data["progress"]
    assert p["completed"] == 1 and p["blocked"] == 1 and p["needs_review"] == 1
    assert p["pending"] == total - 1
    assert p["progress_percent"] == round(1 / total * 100, 1)

    # Notes update without status change preserves status and records history.
    client.patch(f"/api/projects/{pid}/tasks/T-002", json={"notes": "Escalated to owner"}, headers=headers)
    data = client.get(f"/api/projects/{pid}/tasks", headers=headers).json()
    t2_now = next(t for t in data["tasks"] if t["task_id"] == "T-002")
    assert t2_now["status"] == "blocked" and t2_now["notes"] == "Escalated to owner" and t2_now["blocker"] == "Waiting for DB hosting decision"

    # Reopen a completed task: progress must decrease again.
    res = client.patch(f"/api/projects/{pid}/tasks/T-001", json={"status": "in_progress"}, headers=headers)
    p = res.json()["progress"]
    assert p["completed"] == 0 and p["in_progress"] == 1 and p["progress_percent"] == 0.0

    # History is persisted.
    hist = client.get(f"/api/projects/{pid}/tasks/T-001/history", headers=headers).json()
    transitions = [(h["from_status"], h["to_status"]) for h in hist["history"]]
    assert ("not_started", "completed") in transitions
    assert ("completed", "in_progress") in transitions

    # Validation of inputs.
    assert client.patch(f"/api/projects/{pid}/tasks/T-001", json={"status": "done"}, headers=headers).status_code == 422
    assert client.patch(f"/api/projects/{pid}/tasks/T-999", json={"status": "completed"}, headers=headers).status_code == 404
    assert client.patch(f"/api/projects/{pid}/tasks/T-001", json={}, headers=headers).status_code == 422

    # Phase progress reflects real statuses.
    data = client.get(f"/api/projects/{pid}/tasks", headers=headers).json()
    for ph in data["progress"]["phases"]:
        phase_tasks = [t for t in data["tasks"] if t["phase"] == ph["phase"]]
        assert ph["total"] == len(phase_tasks)
        assert ph["completed"] == sum(1 for t in phase_tasks if t["status"] == "completed")


# ------------------------------------------------------------------ exports


def test_exports_and_execution_history(client):
    headers = register(client)
    project = make_ready_project(client, headers)
    pid = project["id"]
    generate(client, headers, pid)

    md = client.get(f"/api/projects/{pid}/export/blueprint.md", headers=headers)
    assert md.status_code == 200
    assert "text/markdown" in md.headers["content-type"]
    assert "attachment" in md.headers["content-disposition"]
    text = md.text
    for heading in ["## A. Project definition", "## B. Stack selection", "## C. System architecture", "## D. Database design", "## E. API specification", "## F. User workflows", "## G. Security and privacy", "## H. Development roadmap", "## I. Human vs AI plan", "## J. Risk analysis", "## K. Agentic AI design"]:
        assert heading in text, heading
    assert "```mermaid" in text
    assert "## Research sources" in text
    assert "example.com/mock/" in text  # source links preserved

    js = client.get(f"/api/projects/{pid}/export/blueprint.json", headers=headers)
    assert js.status_code == 200
    payload = js.json()
    assert {"project", "blueprint", "validation", "research", "tasks"}.issubset(payload.keys())
    assert payload["validation_status"] == "passed"
    assert payload["blueprint"]["task_sheet"]
    assert payload["research"]["findings"]

    tasks_md = client.get(f"/api/projects/{pid}/export/tasks.md", headers=headers).text
    assert "Development Task Sheet" in tasks_md and "T-001" in tasks_md and "0%" in tasks_md
    assert "Acceptance criteria" in tasks_md

    research_md = client.get(f"/api/projects/{pid}/export/research.md", headers=headers).text
    assert "Research Report" in research_md
    assert "Date accessed" in research_md and "Confidence" in research_md and "Evidence / excerpt" in research_md
    assert "https://example.com/mock/" in research_md
    assert "MOCK source" in research_md

    validation_md = client.get(f"/api/projects/{pid}/export/validation.md", headers=headers).text
    assert "Validation Report" in validation_md
    assert "PASSED" in validation_md and "FAIL" in validation_md and "PASS" in validation_md
    assert "Revision history" in validation_md

    # Export requires authentication.
    assert client.get(f"/api/projects/{pid}/export/blueprint.md").status_code == 401
    assert client.get(f"/api/projects/{pid}/export/unknown.md", headers=headers).status_code == 404

    # Execution history is preserved and includes llm call details without secrets.
    history = client.get(f"/api/projects/{pid}/history", headers=headers).json()
    event_types = [e["event_type"] for e in history["events"]]
    for et in ["pipeline_started", "research_started", "research_completed", "architect_completed", "critique_completed", "revision_requested", "validation_passed", "pipeline_completed", "llm_call"]:
        assert et in event_types, et
    llm_events = [e for e in history["events"] if e["event_type"] == "llm_call"]
    assert llm_events and all(e["data"].get("provider") and e["data"].get("model") for e in llm_events)
    assert all("Authorization" not in json.dumps(e) and "api_key" not in json.dumps(e).lower() for e in history["events"])


# ------------------------------------------------------------------ auth and security


def test_auth_flows_and_role_checks(client):
    # Weak password rejected
    assert client.post("/api/auth/register", json={"email": "weak@example.com", "password": "short", "name": "W"}).status_code == 422
    assert client.post("/api/auth/register", json={"email": "bad-email", "password": "longenough1"}).status_code == 422
    first = client.post("/api/auth/register", json={"email": "First@Example.com", "password": "password123", "name": "First"})
    assert first.status_code == 201 and first.json()["user"]["role"] == "admin"
    duplicate = client.post("/api/auth/register", json={"email": "first@example.com", "password": "password123"})
    assert duplicate.status_code == 409
    second = client.post("/api/auth/register", json={"email": "second@example.com", "password": "password123", "name": "Second"})
    assert second.status_code == 201 and second.json()["user"]["role"] == "user"

    # Login
    assert client.post("/api/auth/login", json={"email": "first@example.com", "password": "wrong-password"}).status_code == 401
    ok = client.post("/api/auth/login", json={"email": "FIRST@example.com", "password": "password123"})
    assert ok.status_code == 200
    headers = {"Authorization": f"Bearer {ok.json()['token']}"}
    assert client.get("/api/auth/me", headers=headers).json()["user"]["email"] == "first@example.com"

    # Token tampering / missing token
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {ok.json()['token']}x"}).status_code == 401
    assert client.get("/api/projects").status_code == 401
    assert client.get("/api/auth/me", headers={"Authorization": "Bearer garbage"}).status_code == 401

    # Admin-only route
    user_headers = {"Authorization": f"Bearer {second.json()['token']}"}
    assert client.get("/api/admin/overview", headers=user_headers).status_code == 403
    assert client.get("/api/admin/overview", headers=headers).status_code == 200

    # Password change
    assert client.post("/api/settings/password", json={"current_password": "wrong", "new_password": "newpassword123"}, headers=headers).status_code == 401
    assert client.post("/api/settings/password", json={"current_password": "password123", "new_password": "newpassword123"}, headers=headers).status_code == 200
    assert client.post("/api/auth/login", json={"email": "first@example.com", "password": "password123"}).status_code == 401
    assert client.post("/api/auth/login", json={"email": "first@example.com", "password": "newpassword123"}).status_code == 200


def test_security_headers_safe_errors_and_env_key_status(client, monkeypatch):
    secret = "AIza" + "TEST_SECRET_KEY_VALUE_1234567890"
    monkeypatch.setenv("GEMINI_API_KEY", secret)
    headers = register(client)

    res = client.get("/api/projects", headers=headers)
    assert res.headers["x-content-type-options"] == "nosniff"
    assert res.headers["x-frame-options"] == "DENY"
    assert "default-src 'self'" in res.headers["content-security-policy"]
    assert res.headers["cache-control"] == "no-store"

    missing = client.get("/api/projects/999999", headers=headers)
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "not_found"
    assert "Traceback" not in missing.text

    api_404 = client.get("/api/does-not-exist", headers=headers)
    assert api_404.status_code == 404 and api_404.json()["error"]["code"] == "not_found"

    bad = client.post("/api/projects", json={"prompt": 12345}, headers=headers)
    assert bad.status_code == 422
    assert bad.json()["error"]["code"] == "validation_error"

    overview = client.get("/api/admin/overview", headers=headers)
    assert overview.status_code == 200
    assert secret not in overview.text
    keys = {k["name"]: k["configured"] for k in overview.json()["env_keys"]}
    assert keys["GEMINI_API_KEY"] is True and keys["TAVILY_API_KEY"] is False
    assert "api_key" not in {k.lower() for p in overview.json()["providers"] for k in p["config"].keys()}


def test_redaction_removes_provider_key_patterns_and_env_values(monkeypatch):
    tavily_fake = "tvly-" + "SECRETTAVILYKEY123"
    monkeypatch.setenv("TAVILY_API_KEY", tavily_fake)
    samples = [
        "AIza" + "SyA1234567890abcdefghijklmnopqrstuv",
        "gsk_" + "abcdefghijklmnopqrstuvwxyz123456",
        "sk-or-v1-" + "abcdef1234567890abcdef1234567890",
        tavily_fake,
        "Authorization: Bearer " + "abcdefghijklmnopqrstuvwxyz",
        "api_key=" + "supersecretvalue123",
    ]
    for sample in samples:
        out = redact_text(sample)
        assert "SECRET" not in out and "abcdefghijklmnop" not in out and "supersecretvalue123" not in out, (sample, out)
    assert "[REDACTED" in redact_text(samples[0])


def test_delete_project_removes_its_data(client):
    headers = register(client)
    project = make_ready_project(client, headers)
    pid = project["id"]
    generate(client, headers, pid)
    assert client.delete(f"/api/projects/{pid}", headers=headers).json()["deleted"] is True
    assert client.get(f"/api/projects/{pid}", headers=headers).status_code == 404
    assert client.get("/api/projects", headers=headers).json()["projects"] == []


def test_validate_public_url_rejects_metadata_and_allows_public_ip():
    assert validate_public_url("https://93.184.216.34/app", resolve_dns=False) == "https://93.184.216.34/app"
    try:
        validate_public_url("http://169.254.169.254/latest/meta-data/", resolve_dns=False)
        assert False, "metadata IP must be blocked"
    except UnsafeURLError:
        pass
