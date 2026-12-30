"""Project lifecycle, central AI conversation, clarification and generation routes."""
from __future__ import annotations

from typing import Optional
from urllib.parse import urlparse

from fastapi import APIRouter, BackgroundTasks, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..agents.orchestrator import orchestrate_turn
from ..agents.pipeline import run_pipeline
from ..db import get_db
from ..deps import get_current_user, get_owned_project
from ..errors import AppError, ConflictError, NotFoundError, ValidationAppError
from ..llm.errors import LLMError
from ..llm.router import get_router
from ..models import ClarificationResponse, ConversationMessage, ExecutionEvent, Project, ProjectRequirement, User
from ..schemas import ProjectAnswersRequest, ProjectCreateRequest
from ..security import UnsafeURLError, redact_text, validate_public_url
from ..services.trace import add_event
from ..services.views import project_detail, project_summary

router = APIRouter(prefix="/api/projects", tags=["projects"])

PROJECT_TYPE_KINDS = {"idea", "problem", "existing_system", "feature_request", "workflow", "agent_idea"}


def _safe_url_or_error(url: str) -> str:
    try:
        return validate_public_url(url.strip(), resolve_dns=False)
    except UnsafeURLError as exc:
        raise ValidationAppError(f"Existing app URL is not allowed: {exc}") from exc


@router.post("", status_code=201)
async def create_project(payload: ProjectCreateRequest, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    prompt = payload.prompt.strip()
    if len(prompt) < 5:
        raise ValidationAppError("Describe your idea in at least a few words")
    existing_url: Optional[str] = None
    if payload.existing_url and payload.existing_url.strip():
        existing_url = _safe_url_or_error(payload.existing_url)
        if not urlparse(existing_url).hostname:
            raise ValidationAppError("Existing app URL is invalid")
    title = payload.title.strip() or "Untitled project"
    project = Project(
        user_id=user.id,
        title=title,
        initial_prompt=prompt,
        project_type=payload.project_type,
        stage="clarifying",
        domain=[],
        validation_status="pending",
    )
    db.add(project)
    db.flush()
    db.add(ProjectRequirement(project_id=project.id, kind=payload.project_type, content=prompt))
    if existing_url:
        db.add(ProjectRequirement(project_id=project.id, kind="existing_url", content=existing_url))
    db.commit()

    emit = lambda et, st, msg, data=None: add_event(project.id, None, et, st, msg, data)
    try:
        turn = await orchestrate_turn(
            get_router(),
            prompt=prompt,
            project_type=payload.project_type,
            existing_url=existing_url,
            title=title,
            round_no=0,
            answers=[],
            project_id=project.id,
            trace=lambda et, msg, data: emit(et, "orchestrator", msg, data),
        )
    except LLMError as exc:
        # Clean up so the dashboard is not left with a half-created project.
        db.delete(project)
        db.commit()
        raise AppError(
            "The AI orchestrator is not available right now. " + redact_text(str(exc), 400),
            status_code=503,
            code="orchestrator_unavailable",
            details={"reasons": getattr(exc, "reasons", []), "attempts": getattr(exc, "attempts", [])},
        ) from exc

    project = db.get(Project, project.id)
    project.title = (turn.title or title)[:200]
    project.domain = turn.domain
    db.add(ConversationMessage(project_id=project.id, role="user", kind="message", content=prompt))
    if turn.ready_to_generate and turn.brief is not None:
        project.brief_json = turn.brief.model_dump()
        project.stage = "ready"
        db.add(
            ConversationMessage(
                project_id=project.id,
                role="assistant",
                kind="brief",
                content="I have enough information. Here is the structured project brief for your review.",
                data_json={"brief": turn.brief.model_dump(), "understanding": turn.understanding, "assumptions": turn.assumptions},
            )
        )
        db.commit()
        emit("brief_created", "orchestrator", "Orchestrator created the structured project brief", {"domain": turn.domain, "features": len(turn.brief.key_features)})
    else:
        project.stage = "clarifying"
        qdata = [q.model_dump() for q in turn.questions]
        db.add(
            ConversationMessage(
                project_id=project.id,
                role="assistant",
                kind="question",
                content="Before I build the brief, I need a little more detail.",
                data_json={"questions": qdata, "understanding": turn.understanding},
            )
        )
        db.commit()
        emit("orchestrator_questions", "orchestrator", f"Orchestrator asked {len(qdata)} follow-up question(s)", {"questions": [q["question"] for q in qdata]})
    emit("project_created", "project", "Project created", {"project_type": payload.project_type, "domain": turn.domain})
    db.refresh(project)
    return project_detail(db, project)


@router.get("")
def list_projects(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    projects = db.scalars(select(Project).where(Project.user_id == user.id).order_by(Project.updated_at.desc())).all()
    return {"projects": [project_summary(db, p) for p in projects]}


@router.get("/{project_id}")
def get_project(project_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    project = get_owned_project(project_id, user, db)
    return project_detail(db, project)


@router.delete("/{project_id}")
def delete_project(project_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    project = get_owned_project(project_id, user, db)
    if project.stage == "generating":
        raise ConflictError("Cannot delete a project while blueprint generation is running")
    db.delete(project)
    db.commit()
    return {"deleted": True}


@router.post("/{project_id}/answers")
async def submit_answers(project_id: int, payload: ProjectAnswersRequest, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    project = get_owned_project(project_id, user, db)
    if project.stage != "clarifying":
        raise ConflictError("This project is not waiting for clarification answers")
    if any(not a.answer.strip() for a in payload.answers):
        raise ValidationAppError("Answers cannot be empty")

    last_question = db.scalar(
        select(ConversationMessage)
        .where(ConversationMessage.project_id == project.id, ConversationMessage.kind == "question")
        .order_by(ConversationMessage.id.desc())
    )
    pending = ((last_question.data_json or {}).get("questions") if last_question else None) or []
    by_id = {q.get("id"): q.get("question", "") for q in pending if isinstance(q, dict)}
    answered_ids = {a.question_id for a in payload.answers}

    # Use existing clarification answers (prior rounds) + new answers for the orchestrator.
    prior = list(db.scalars(select(ClarificationResponse).where(ClarificationResponse.project_id == project.id).order_by(ClarificationResponse.id)))
    # Drop previously stored answers for questions that are being answered again.
    existing_answers: list[tuple[str, str, str]] = [(c.question_id, c.question, c.answer) for c in prior if c.question_id not in answered_ids]
    new_answers: list[tuple[str, str, str]] = [
        (a.question_id, by_id.get(a.question_id, a.question_id), a.answer.strip()) for a in payload.answers
    ]
    all_answers = existing_answers + new_answers
    next_round = project.followup_rounds + 1

    try:
        turn = await orchestrate_turn(
            get_router(),
            prompt=project.initial_prompt,
            project_type=project.project_type,
            existing_url=next((r.content for r in project.requirements if r.kind == "existing_url"), None),
            title=project.title,
            round_no=next_round,
            answers=[{"question_id": qid, "question": q, "answer": a} for qid, q, a in all_answers],
            project_id=project.id,
            trace=lambda et, msg, data: add_event(project.id, None, et, "orchestrator", msg, data),
        )
    except LLMError as exc:
        raise AppError(
            "The AI orchestrator is not available right now. " + redact_text(str(exc), 400),
            status_code=503,
            code="orchestrator_unavailable",
            details={"reasons": getattr(exc, "reasons", []), "attempts": getattr(exc, "attempts", [])},
        ) from exc

    project = db.get(Project, project.id)
    for qid, q, a in new_answers:
        db.add(ClarificationResponse(project_id=project.id, round=next_round, question_id=qid, question=q, answer=a))
        db.add(ProjectRequirement(project_id=project.id, kind="clarification", content=f"{q}: {a}"))
    project.followup_rounds = next_round
    db.add(ConversationMessage(project_id=project.id, role="user", kind="answer", content="\n".join(f"{q}: {a}" for _, q, a in new_answers)))
    project.title = (project.title if project.title and project.title != "Untitled project" else turn.title)[:200]
    project.domain = turn.domain
    if turn.ready_to_generate and turn.brief is not None:
        project.brief_json = turn.brief.model_dump()
        project.stage = "ready"
        db.add(
            ConversationMessage(
                project_id=project.id,
                role="assistant",
                kind="brief",
                content="Thank you. The brief is ready. Review it and start blueprint generation when you are ready.",
                data_json={"brief": turn.brief.model_dump(), "assumptions": turn.assumptions},
            )
        )
        add_event(project.id, None, "brief_created", "orchestrator", "Orchestrator finalized the structured project brief", {"domain": turn.domain, "round": next_round})
    else:
        project.stage = "clarifying"
        qdata = [q.model_dump() for q in turn.questions]
        db.add(
            ConversationMessage(
                project_id=project.id,
                role="assistant",
                kind="question",
                content="A few more details will make the blueprint much stronger.",
                data_json={"questions": qdata, "understanding": turn.understanding},
            )
        )
        add_event(project.id, None, "orchestrator_questions", "orchestrator", f"Orchestrator asked {len(qdata)} more follow-up question(s)", {"questions": [q["question"] for q in qdata]})
    db.commit()
    db.refresh(project)
    return project_detail(db, project)


@router.post("/{project_id}/generate", status_code=202)
def generate_blueprint(project_id: int, background_tasks: BackgroundTasks, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    project = get_owned_project(project_id, user, db)
    if project.stage == "generating":
        raise ConflictError("Blueprint generation is already running for this project")
    if project.stage not in ("ready", "completed", "failed") or not project.brief_json:
        raise ConflictError("The project brief is not ready yet. Answer the orchestrator's questions first.")
    project.stage = "generating"
    project.generation_error = None
    db.add(ExecutionEvent(project_id=project.id, run_id=None, event_type="generation_queued", stage="pipeline", message="Blueprint generation queued by user"))
    db.commit()
    background_tasks.add_task(run_pipeline, project.id)
    return {"status": "generating", "project_id": project.id}
