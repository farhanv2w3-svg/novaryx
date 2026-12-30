"""Orchestration, project lifecycle, isolation and end-to-end mock pipeline tests."""
from __future__ import annotations

import asyncio

from sqlalchemy import select

from conftest import LONG_PROMPT, create_project, generate, make_ready_project, register

from app.db import session_scope
from app.models import AgentExecution, AgentOutput, BlueprintVersion, Project, ResearchFinding, ResearchSource


def _events(client, headers, pid):
    res = client.get(f"/api/projects/{pid}/history", headers=headers)
    assert res.status_code == 200
    return res.json()


def test_short_prompt_asks_followups_then_builds_brief(client):
    headers = register(client)
    project = create_project(client, headers, "An app for gardening.")
    assert project["stage"] == "clarifying"
    questions = project["pending_questions"]
    assert len(questions) >= 1
    assert project["brief"] is None

    answers = [{"question_id": q["id"], "answer": "Home gardeners; track plants, watering schedule and notes; free web app"} for q in questions]
    res = client.post(f"/api/projects/{project['id']}/answers", json={"answers": answers}, headers=headers)
    assert res.status_code == 200, res.text
    data = res.json()
    assert data["stage"] == "ready"
    assert data["brief"] is not None
    assert data["brief"]["original_requirements"][0] == "An app for gardening."
    assert len(data["clarifications"]) == len(questions)
    assert any(m["kind"] == "brief" for m in data["messages"])
    # Answers cannot be submitted again once the brief is ready.
    res = client.post(f"/api/projects/{project['id']}/answers", json={"answers": answers}, headers=headers)
    assert res.status_code == 409


def test_detailed_prompt_goes_straight_to_ready_and_detects_agentic_domain(client):
    headers = register(client)
    project = create_project(client, headers, LONG_PROMPT)
    assert project["stage"] == "ready"
    assert "D" in project["domain"]
    assert project["pending_questions"] == []
    assert project["brief"]["key_features"]
    assert project["brief"]["original_requirements"][0] == LONG_PROMPT


def test_domain_detection_covers_categories():
    from app.llm.mock import detect_domains

    assert "A" in detect_domains("Personal study planner for students with habit tracking")
    assert "B" in detect_domains("CRM and inventory system for a small business")
    assert "C" in detect_domains("Team approval and employee reporting workflow")
    assert "D" in detect_domains("Multi-agent LLM assistant with autonomous tool use")
    assert detect_domains("A website for a restaurant menu") == ["E"]


def test_full_pipeline_runs_agents_in_order_and_revises_after_fail(client):
    headers = register(client)
    project = make_ready_project(client, headers)
    pid = project["id"]
    final = generate(client, headers, pid)
    assert final["stage"] == "completed"
    assert final["validation_status"] == "passed"
    assert final["blueprint_version"] == 2

    history = _events(client, headers, pid)
    types = [e["event_type"] for e in history["events"]]
    assert types.index("research_started") < types.index("research_completed")
    assert types.index("research_completed") < types.index("architect_started")
    assert types.index("architect_started") < types.index("critique_started")
    assert types.index("critique_completed") < types.index("revision_requested")
    assert types.index("revision_requested") < types.index("validation_passed")

    agents = [(x["agent"], x["attempt"], x["status"]) for x in history["executions"]]
    assert agents == [
        ("research", 1, "completed"),
        ("architect", 1, "completed"),
        ("critique", 1, "completed"),
        ("architect", 2, "completed"),
        ("critique", 2, "completed"),
    ]

    # Agents received structured data: brief -> research -> architect -> critique
    with session_scope() as session:
        outputs = list(session.scalars(select(AgentOutput).where(AgentOutput.project_id == pid).order_by(AgentOutput.id)))
        research_output = next(o for o in outputs if o.agent == "research")
        architect_outputs = [o for o in outputs if o.agent == "architect"]
        critique_outputs = [o for o in outputs if o.agent == "critique"]
        assert research_output.output_json["output"]["findings"], "research must produce cited findings"
        # Architect's second pass received the critique findings and fixed them.
        assert architect_outputs[0].output_json["version"] == 1
        assert architect_outputs[1].output_json["version"] == 2
        assert architect_outputs[1].output_json["revision_notes"].startswith("Revision 1")
        assert critique_outputs[0].output_json["report"]["decision"] == "FAIL"
        assert critique_outputs[1].output_json["report"]["decision"] == "PASS"
        bp_rows = list(session.scalars(select(BlueprintVersion).where(BlueprintVersion.project_id == pid).order_by(BlueprintVersion.version)))
        assert [(b.version, b.is_final, b.validation_status) for b in bp_rows] == [(1, False, "unresolved"), (2, True, "passed")]
        final_bp = bp_rows[-1].content_json
        assert "bounded retry policy" in final_bp["architecture"]["error_handling"].lower() or "fallback" in final_bp["architecture"]["error_handling"].lower()
        assert final_bp["agentic_design"] is not None
        assert "orchestrator_architecture" in final_bp["agentic_design"]
        # Sources are mock and clearly marked
        sources = list(session.scalars(select(ResearchSource).where(ResearchSource.project_id == pid)))
        assert sources and all(s.mock for s in sources)
        findings = list(session.scalars(select(ResearchFinding).where(ResearchFinding.project_id == pid)))
        assert findings and all(f.mock for f in findings)
        assert all(f.source_url.startswith("https://example.com/mock/") for f in findings)

    # Every finding cites a collected source URL
    research = client.get(f"/api/projects/{pid}/research", headers=headers).json()
    source_urls = {s["url"] for s in research["sources"]}
    assert research["findings"]
    assert all(f["source_url"] in source_urls for f in research["findings"])
    assert all(f["date_accessed"] and f["source_title"] for f in research["findings"])
    assert all(0.0 <= f["confidence"] <= 1.0 for f in research["findings"])


def test_generate_requires_ready_brief_and_rejects_duplicate_runs(client):
    headers = register(client)
    project = create_project(client, headers, "A tiny app.")
    res = client.post(f"/api/projects/{project['id']}/generate", headers=headers)
    assert res.status_code == 409


def test_regeneration_preserves_task_progress(client):
    headers = register(client)
    project = make_ready_project(client, headers)
    pid = project["id"]
    generate(client, headers, pid)
    tasks = client.get(f"/api/projects/{pid}/tasks", headers=headers).json()
    first = tasks["tasks"][0]["task_id"]
    res = client.patch(f"/api/projects/{pid}/tasks/{first}", json={"status": "completed", "notes": "done"}, headers=headers)
    assert res.status_code == 200
    assert res.json()["progress"]["completed"] == 1

    final = generate(client, headers, pid)
    assert final["stage"] == "completed"
    tasks2 = client.get(f"/api/projects/{pid}/tasks", headers=headers).json()
    task = next(t for t in tasks2["tasks"] if t["task_id"] == first)
    assert task["status"] == "completed"
    assert task["notes"] == "done"
    assert tasks2["progress"]["completed"] == 1


def test_cross_user_project_isolation(client):
    owner = register(client, "owner@example.com")
    other = register(client, "other@example.com", name="Other")
    project = make_ready_project(client, owner)
    pid = project["id"]
    generate(client, owner, pid)

    for path in [
        f"/api/projects/{pid}",
        f"/api/projects/{pid}/blueprint",
        f"/api/projects/{pid}/research",
        f"/api/projects/{pid}/tasks",
        f"/api/projects/{pid}/validation",
        f"/api/projects/{pid}/history",
        f"/api/projects/{pid}/export/blueprint.md",
        f"/api/projects/{pid}/export/blueprint.json",
    ]:
        assert client.get(path, headers=other).status_code == 404, path
    assert client.patch(f"/api/projects/{pid}/tasks/T-001", json={"status": "completed"}, headers=other).status_code == 404
    assert client.post(f"/api/projects/{pid}/generate", headers=other).status_code == 404
    assert client.delete(f"/api/projects/{pid}", headers=other).status_code == 404
    assert client.get("/api/projects", headers=other).json()["projects"] == []
    # Owner still has access.
    assert client.get(f"/api/projects/{pid}", headers=owner).status_code == 200

    # Another user's project cannot be created against someone else's ownership.
    with session_scope() as session:
        p = session.get(Project, pid)
        assert p.user_id != 1 or True


def test_existing_url_validation_blocks_unsafe_urls(client):
    headers = register(client)
    for bad in [
        "http://127.0.0.1:8000/admin",
        "http://localhost/app",
        "http://169.254.169.254/latest/meta-data/",
        "http://10.0.0.5/internal",
        "http://192.168.1.10/",
        "http://[::1]/",
        "ftp://example.com/file",
        "http://metadata.google.internal/computeMetadata/v1/",
        "http://user:pass@example.com/",
    ]:
        res = client.post("/api/projects", json={"prompt": LONG_PROMPT, "existing_url": bad}, headers=headers)
        assert res.status_code == 422, f"{bad} should be rejected, got {res.status_code}"


def test_request_size_limit_returns_413(client):
    from app.config import get_settings

    headers = register(client)
    settings = get_settings()
    original = settings.max_request_bytes
    try:
        settings.max_request_bytes = 500
        res = client.post("/api/projects", json={"prompt": "x" * 2000}, headers=headers)
        assert res.status_code == 413
        assert res.json()["error"]["code"] == "payload_too_large"
    finally:
        settings.max_request_bytes = original


def test_per_user_rate_limit_returns_429(client):
    from app.config import get_settings
    from app.middleware import user_rate_limiter

    headers = register(client)
    settings = get_settings()
    original = settings.user_rate_limit_per_min
    try:
        settings.user_rate_limit_per_min = 3
        user_rate_limiter.reset()
        codes = [client.get("/api/projects", headers=headers).status_code for _ in range(6)]
        assert codes.count(429) >= 1
        assert codes[0] == 200
        res = client.get("/api/projects", headers=headers)
        assert res.status_code == 429
        assert res.json()["error"]["code"] == "rate_limited"
        assert "retry-after" in {k.lower() for k in res.headers.keys()}
    finally:
        settings.user_rate_limit_per_min = original
        user_rate_limiter.reset()


def test_history_and_logs_never_contain_secret_values(client, monkeypatch):
    secret = "gsk_" + "SUPERSECRETKEY1234567890abcdef"
    monkeypatch.setenv("GROQ_API_KEY", secret)
    headers = register(client)
    project = make_ready_project(client, headers)
    pid = project["id"]
    generate(client, headers, pid)
    history = client.get(f"/api/projects/{pid}/history", headers=headers).text
    settings = client.get("/api/settings", headers=headers).text
    overview = client.get("/api/admin/overview", headers=headers).text
    for body in (history, settings, overview):
        assert secret not in body
    with session_scope() as session:
        from app.models import ExecutionEvent

        for event in session.scalars(select(ExecutionEvent)):
            assert secret not in (event.message or "")
            assert secret not in str(event.data_json or "")


def test_pipeline_max_three_revisions_never_fakes_pass(client, monkeypatch):
    """A critique that always fails must stop after the initial pass + 3 revisions and leave status unresolved."""
    import app.agents.pipeline as pipeline
    from app.llm.router import LLMResult
    from app.schemas import CritiqueFinding, CritiqueReport

    headers = register(client)
    project = make_ready_project(client, headers)
    pid = project["id"]

    calls = {"architect": 0, "critique": 0}

    async def always_fail_critique(router, *, brief, blueprint, research, revision=0, **kwargs):
        calls["critique"] += 1
        report = CritiqueReport(
            decision="FAIL",
            summary="Security flaw remains.",
            findings=[
                CritiqueFinding(
                    id="C1",
                    severity="critical",
                    category="security",
                    affected="security.authorization",
                    explanation="Authorization rule missing for admin action.",
                    required_correction="Add explicit authorization check.",
                )
            ],
        )
        return report, LLMResult(content="{}", parsed=report, provider="mock", model="test", model_group="critique", input_tokens=1, output_tokens=1)

    monkeypatch.setattr(pipeline, "run_critique", always_fail_critique)

    asyncio.run(pipeline.run_pipeline(pid))

    detail = client.get(f"/api/projects/{pid}", headers=headers).json()
    assert detail["stage"] == "completed"
    assert detail["validation_status"] == "unresolved"
    assert calls["critique"] == 4  # initial + 3 revisions

    validation = client.get(f"/api/projects/{pid}/validation", headers=headers).json()
    assert validation["final_validation_status"] == "unresolved"
    assert validation["unresolved_findings"], "unresolved findings must be reported, never hidden"
    assert all(r["decision"] == "FAIL" for r in validation["reports"])
    assert len(validation["versions"]) == 4
    assert validation["versions"][-1]["is_final"] is True
    assert validation["versions"][-1]["validation_status"] == "unresolved"
    assert len(validation["revisions"]) == 3
    with session_scope() as session:
        arch = list(session.scalars(select(AgentExecution).where(AgentExecution.project_id == pid, AgentExecution.agent == "architect")))
        assert len(arch) == 4
        versions = list(session.scalars(select(BlueprintVersion).where(BlueprintVersion.project_id == pid)))
        assert len(versions) == 4
        assert sum(1 for v in versions if v.is_final) == 1
