"""Read-side serializers used by API routers."""
from __future__ import annotations

from datetime import datetime
from typing import Any, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..models import (
    AgentExecution,
    AgentOutput,
    BlueprintVersion,
    ClarificationResponse,
    ConversationMessage,
    CritiqueReport,
    ExecutionEvent,
    Project,
    ProjectRequirement,
    ResearchFinding,
    ResearchSource,
    RevisionHistory,
    TaskStatusHistory,
    DevelopmentTask,
)
from .exports import blueprint_to_markdown
from .tasks import compute_progress, serialize_tasks


def iso(dt: Optional[datetime]) -> Optional[str]:
    return dt.isoformat() if dt else None


def user_public(user) -> dict[str, Any]:
    return {"id": user.id, "email": user.email, "name": user.name, "role": user.role, "created_at": iso(user.created_at)}


def _messages(db: Session, project_id: int) -> list[dict[str, Any]]:
    rows = db.scalars(select(ConversationMessage).where(ConversationMessage.project_id == project_id).order_by(ConversationMessage.id))
    return [
        {"id": m.id, "role": m.role, "kind": m.kind, "content": m.content, "data": m.data_json, "created_at": iso(m.created_at)}
        for m in rows
    ]


def _tasks(db: Session, project_id: int):
    return list(db.scalars(select(DevelopmentTask).where(DevelopmentTask.project_id == project_id)))


def project_summary(db: Session, project: Project) -> dict[str, Any]:
    progress = compute_progress(_tasks(db, project.id))
    has_blueprint = db.scalar(select(BlueprintVersion.id).where(BlueprintVersion.project_id == project.id).limit(1)) is not None
    return {
        "id": project.id,
        "title": project.title,
        "initial_prompt": project.initial_prompt,
        "domain": project.domain or [],
        "project_type": project.project_type,
        "stage": project.stage,
        "validation_status": project.validation_status,
        "generation_error": project.generation_error,
        "created_at": iso(project.created_at),
        "updated_at": iso(project.updated_at),
        "progress": progress,
        "has_blueprint": has_blueprint,
    }


def project_detail(db: Session, project: Project) -> dict[str, Any]:
    out = project_summary(db, project)
    messages = _messages(db, project.id)
    pending_questions: list[dict[str, Any]] = []
    for m in reversed(messages):
        if m["kind"] == "question" and project.stage == "clarifying":
            pending_questions = (m.get("data") or {}).get("questions") or []
            break
    requirements = [
        {"id": r.id, "kind": r.kind, "content": r.content, "created_at": iso(r.created_at)}
        for r in db.scalars(select(ProjectRequirement).where(ProjectRequirement.project_id == project.id).order_by(ProjectRequirement.id))
    ]
    clarifications = [
        {"id": c.id, "round": c.round, "question_id": c.question_id, "question": c.question, "answer": c.answer, "created_at": iso(c.created_at)}
        for c in db.scalars(select(ClarificationResponse).where(ClarificationResponse.project_id == project.id).order_by(ClarificationResponse.id))
    ]
    latest_report = db.scalar(
        select(CritiqueReport).where(CritiqueReport.project_id == project.id).order_by(CritiqueReport.id.desc())
    )
    final_version = db.scalar(
        select(BlueprintVersion).where(BlueprintVersion.project_id == project.id).order_by(BlueprintVersion.version.desc())
    )
    return {
        **out,
        "brief": project.brief_json,
        "messages": messages,
        "pending_questions": pending_questions,
        "requirements": requirements,
        "clarifications": clarifications,
        "followup_rounds": project.followup_rounds,
        "has_blueprint": final_version is not None,
        "blueprint_version": final_version.version if final_version else None,
        "latest_validation": {
            "decision": latest_report.decision,
            "summary": latest_report.summary,
            "blueprint_version": latest_report.blueprint_version,
        }
        if latest_report
        else None,
        "system": {
            "mock_mode": get_settings().mock_mode,
            "free_only_mode": get_settings().free_only_mode,
            "max_revisions": get_settings().max_revisions,
        },
    }


def research_payload(db: Session, project_id: int) -> dict[str, Any]:
    latest = db.scalar(select(ResearchSource).where(ResearchSource.project_id == project_id).order_by(ResearchSource.id.desc()))
    run_id = latest.run_id if latest else None
    sources: list[dict[str, Any]] = []
    findings: list[dict[str, Any]] = []
    summary = ""
    gaps: list[str] = []
    if run_id:
        for s in db.scalars(select(ResearchSource).where(ResearchSource.project_id == project_id, ResearchSource.run_id == run_id).order_by(ResearchSource.id)):
            sources.append(
                {
                    "id": s.id,
                    "url": s.url,
                    "title": s.title,
                    "source_type": s.source_type,
                    "date_accessed": s.date_accessed,
                    "provider": s.provider,
                    "snippet": s.snippet,
                    "mock": s.mock,
                }
            )
        for f in db.scalars(select(ResearchFinding).where(ResearchFinding.project_id == project_id, ResearchFinding.run_id == run_id).order_by(ResearchFinding.id)):
            findings.append(
                {
                    "id": f.id,
                    "finding_id": f.finding_id,
                    "description": f.description,
                    "source_url": f.source_url,
                    "source_title": f.source_title,
                    "date_accessed": f.date_accessed,
                    "excerpt": f.excerpt,
                    "confidence": f.confidence,
                    "relevance": f.relevance,
                    "mock": f.mock,
                }
            )
        output_row = db.scalar(
            select(AgentOutput).where(AgentOutput.project_id == project_id, AgentOutput.agent == "research").order_by(AgentOutput.id.desc())
        )
        if output_row and isinstance(output_row.output_json, dict):
            research_out = (output_row.output_json.get("output") or {})
            summary = research_out.get("summary") or ""
            gaps = research_out.get("gaps") or []
    return {"run_id": run_id, "findings": findings, "sources": sources, "summary": summary, "gaps": gaps}


def blueprint_payload(db: Session, project: Project, version: Optional[int] = None) -> Optional[dict[str, Any]]:
    rows = list(db.scalars(select(BlueprintVersion).where(BlueprintVersion.project_id == project.id).order_by(BlueprintVersion.version)))
    if not rows:
        return None
    selected = None
    if version is not None:
        selected = next((r for r in rows if r.version == version), None)
    if selected is None:
        selected = next((r for r in reversed(rows) if r.is_final), None) or rows[-1]
    research = research_payload(db, project.id)
    settings = get_settings()
    md = blueprint_to_markdown(
        selected.content_json,
        {
            "title": project.title,
            "validation_status": selected.validation_status if not selected.is_final else project.validation_status,
            "version": selected.version,
            "generated_at": iso(selected.created_at) or "",
            "mode": "mock" if settings.mock_mode else "live",
            "sources": research["sources"],
        },
    )
    return {
        "project_id": project.id,
        "version": selected.version,
        "is_final": selected.is_final,
        "validation_status": selected.validation_status,
        "final_validation_status": project.validation_status,
        "versions": [
            {
                "version": r.version,
                "is_final": r.is_final,
                "validation_status": r.validation_status,
                "created_at": iso(r.created_at),
                "revision_notes": (r.content_json or {}).get("revision_notes", ""),
            }
            for r in rows
        ],
        "blueprint": selected.content_json,
        "markdown": md,
        "sources": research["sources"],
        "research_summary": research["summary"],
        "research_gaps": research["gaps"],
        "brief": project.brief_json,
    }


def validation_payload(db: Session, project: Project) -> dict[str, Any]:
    reports = list(db.scalars(select(CritiqueReport).where(CritiqueReport.project_id == project.id).order_by(CritiqueReport.id)))
    revisions = list(db.scalars(select(RevisionHistory).where(RevisionHistory.project_id == project.id).order_by(RevisionHistory.id)))
    latest = reports[-1] if reports else None
    unresolved = []
    if project.validation_status != "passed" and latest and latest.decision == "FAIL":
        unresolved = [f for f in (latest.findings_json or []) if f.get("severity") in ("critical", "major")]
    versions = list(db.scalars(select(BlueprintVersion).where(BlueprintVersion.project_id == project.id).order_by(BlueprintVersion.version)))
    return {
        "final_validation_status": project.validation_status,
        "reports": [
            {
                "id": r.id,
                "blueprint_version": r.blueprint_version,
                "decision": r.decision,
                "summary": r.summary,
                "findings": r.findings_json or [],
                "requirements_coverage": r.requirements_coverage or [],
                "created_at": iso(r.created_at),
            }
            for r in reports
        ],
        "revisions": [
            {
                "id": r.id,
                "from_version": r.from_version,
                "to_version": r.to_version,
                "changes_summary": r.changes_summary,
                "created_at": iso(r.created_at),
            }
            for r in revisions
        ],
        "unresolved_findings": unresolved,
        "versions": [
            {"version": v.version, "is_final": v.is_final, "validation_status": v.validation_status, "revision_notes": (v.content_json or {}).get("revision_notes", "")}
            for v in versions
        ],
        "max_revisions": get_settings().max_revisions,
    }


def history_payload(db: Session, project: Project, limit: int = 400) -> dict[str, Any]:
    events = list(
        db.scalars(
            select(ExecutionEvent).where(ExecutionEvent.project_id == project.id).order_by(ExecutionEvent.id.desc()).limit(limit)
        )
    )
    executions = list(
        db.scalars(select(AgentExecution).where(AgentExecution.project_id == project.id).order_by(AgentExecution.id))
    )
    return {
        "stage": project.stage,
        "validation_status": project.validation_status,
        "events": [
            {
                "id": e.id,
                "run_id": e.run_id,
                "event_type": e.event_type,
                "stage": e.stage,
                "message": e.message,
                "data": e.data_json,
                "created_at": iso(e.created_at),
            }
            for e in reversed(events)
        ],
        "executions": [
            {
                "id": x.id,
                "run_id": x.run_id,
                "agent": x.agent,
                "attempt": x.attempt,
                "status": x.status,
                "provider": x.provider,
                "model": x.model,
                "started_at": iso(x.started_at),
                "finished_at": iso(x.finished_at),
                "duration_ms": x.duration_ms,
                "error": x.error,
                "prompt_tokens": x.prompt_tokens,
                "completion_tokens": x.completion_tokens,
            }
            for x in executions
        ],
    }


def tasks_payload(db: Session, project_id: int) -> dict[str, Any]:
    payload = serialize_tasks(db, project_id)
    tasks = db.scalars(select(DevelopmentTask).where(DevelopmentTask.project_id == project_id).order_by(DevelopmentTask.sort_order))
    for t, out in zip(tasks, payload["tasks"]):
        out["history"] = [
            {"from_status": h.from_status, "to_status": h.to_status, "note": h.note, "created_at": iso(h.created_at)}
            for h in db.scalars(select(TaskStatusHistory).where(TaskStatusHistory.task_pk == t.id).order_by(TaskStatusHistory.id.desc()).limit(20))
        ]
    return payload
