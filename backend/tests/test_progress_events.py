"""The live step labels in the UI must come from real pipeline progress events."""
from __future__ import annotations

from conftest import generate, make_ready_project, register


def test_pipeline_emits_real_progress_events_for_step_labels(client):
    headers = register(client, email="progress@example.com")
    project = make_ready_project(client, headers)
    pid = project["id"]
    final = generate(client, headers, pid)
    assert final["stage"] == "completed"

    res = client.get(f"/api/projects/{pid}/history", headers=headers)
    assert res.status_code == 200, res.text
    events = res.json()["events"]
    by_type = {}
    for e in events:
        by_type.setdefault(e["event_type"], []).append(e)

    # Every step the screen shows has a real event behind it.
    for name in (
        "pipeline_started",
        "research_started",
        "research_completed",
        "architect_started",
        "architect_completed",
        "critique_started",
        "critique_completed",
        "revision_requested",
        "validation_passed",
        "pipeline_completed",
    ):
        assert name in by_type, f"missing real progress event: {name}"

    # Labels need revision numbers and critique decisions from real event data.
    revisions = [e["data"].get("revision") for e in by_type["architect_started"]]
    assert 0 in revisions and 1 in revisions
    decisions = [e["data"].get("decision") for e in by_type["critique_completed"]]
    assert "FAIL" in decisions and "PASS" in decisions
    assert by_type["pipeline_completed"][-1]["data"]["validation_status"] == "passed"
