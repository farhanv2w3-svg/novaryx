"""Task sheet persistence and progress computation (progress comes only from real statuses)."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import DevelopmentTask, TaskDependency, TaskStatusHistory
from ..schemas import CLASSIFICATION_LABELS, TASK_STATUSES, TASK_STATUS_LABELS, TaskItem, TaskUpdateRequest
from ..errors import NotFoundError, ValidationAppError


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def sync_tasks(session: Session, project_id: int, task_items: list[TaskItem]) -> list[DevelopmentTask]:
    """Upsert tasks from the final blueprint's task sheet. Existing status/notes survive regeneration."""
    existing = {t.task_id: t for t in session.scalars(select(DevelopmentTask).where(DevelopmentTask.project_id == project_id))}
    wanted = {t.task_id for t in task_items}

    # Remove tasks that no longer exist in the blueprint (dependencies/history cascade).
    for tid, task in existing.items():
        if tid not in wanted:
            session.delete(task)
    session.flush()

    by_task_id: dict[str, DevelopmentTask] = {}
    for idx, item in enumerate(task_items):
        task = existing.get(item.task_id)
        if task is None:
            task = DevelopmentTask(project_id=project_id, task_id=item.task_id, status="not_started")
            session.add(task)
        task.title = item.title[:300]
        task.description = item.description
        task.phase = item.phase[:120]
        task.priority = item.priority
        task.estimated_effort = item.estimated_effort[:60]
        task.required_tools = list(item.required_tools)
        task.classification = item.classification
        task.acceptance_criteria = list(item.acceptance_criteria)
        task.sort_order = idx
        by_task_id[item.task_id] = task
    session.flush()

    # Rebuild dependencies.
    for task in by_task_id.values():
        session.query(TaskDependency).filter(TaskDependency.task_pk == task.id).delete()
    session.flush()
    seen_pairs: set[tuple[int, int]] = set()
    for item in task_items:
        task = by_task_id[item.task_id]
        for dep_id in item.dependencies:
            dep_task = by_task_id.get(dep_id)
            if dep_task is None or dep_task.id == task.id:
                continue
            pair = (task.id, dep_task.id)
            if pair in seen_pairs:
                continue
            seen_pairs.add(pair)
            session.add(TaskDependency(task_pk=task.id, depends_on_pk=dep_task.id))
    session.flush()
    return list(by_task_id.values())


def compute_progress(tasks: list[DevelopmentTask]) -> dict[str, Any]:
    total = len(tasks)
    counts = {s: 0 for s in TASK_STATUSES}
    for t in tasks:
        if t.status in counts:
            counts[t.status] += 1
    completed = counts["completed"]
    pending = total - completed
    percent = round((completed / total) * 100, 1) if total else 0.0
    phases: dict[str, dict[str, Any]] = {}
    for t in tasks:
        ph = phases.setdefault(t.phase, {"phase": t.phase, "total": 0, "completed": 0, "in_progress": 0, "blocked": 0, "needs_review": 0, "not_started": 0})
        ph["total"] += 1
        if t.status in ph:
            ph[t.status] += 1
    phase_list = []
    for ph in phases.values():
        ph["progress_percent"] = round((ph["completed"] / ph["total"]) * 100, 1) if ph["total"] else 0.0
        phase_list.append(ph)
    return {
        "total": total,
        "completed": completed,
        "pending": pending,
        "in_progress": counts["in_progress"],
        "blocked": counts["blocked"],
        "needs_review": counts["needs_review"],
        "not_started": counts["not_started"],
        "progress_percent": percent,
        "phases": phase_list,
        "status_labels": TASK_STATUS_LABELS,
        "ai_completed_tasks": 0,  # NOVARYX never marks tasks completed on its own
    }


def serialize_tasks(session: Session, project_id: int) -> dict[str, Any]:
    tasks = list(
        session.scalars(
            select(DevelopmentTask).where(DevelopmentTask.project_id == project_id).order_by(DevelopmentTask.sort_order, DevelopmentTask.id)
        )
    )
    pk_to_task_id = {t.id: t.task_id for t in tasks}
    deps: dict[int, list[str]] = {}
    if tasks:
        rows = session.scalars(select(TaskDependency).where(TaskDependency.task_pk.in_(list(pk_to_task_id.keys()))))
        for d in rows:
            if d.depends_on_pk in pk_to_task_id:
                deps.setdefault(d.task_pk, []).append(pk_to_task_id[d.depends_on_pk])
    items = []
    for t in tasks:
        items.append(
            {
                "id": t.id,
                "task_id": t.task_id,
                "title": t.title,
                "description": t.description,
                "phase": t.phase,
                "priority": t.priority,
                "estimated_effort": t.estimated_effort,
                "required_tools": t.required_tools or [],
                "classification": t.classification,
                "classification_label": CLASSIFICATION_LABELS.get(t.classification, "Unknown"),
                "acceptance_criteria": t.acceptance_criteria or [],
                "status": t.status,
                "status_label": TASK_STATUS_LABELS.get(t.status, t.status),
                "notes": t.notes,
                "blocker": t.blocker,
                "dependencies": sorted(deps.get(t.id, [])),
                "updated_at": t.updated_at.isoformat() if t.updated_at else None,
            }
        )
    return {"tasks": items, "progress": compute_progress(tasks)}


def update_task(session: Session, project_id: int, task_id: str, payload: TaskUpdateRequest, user_id: Optional[int]) -> DevelopmentTask:
    task = session.scalar(select(DevelopmentTask).where(DevelopmentTask.project_id == project_id, DevelopmentTask.task_id == task_id))
    if task is None:
        raise NotFoundError("Task not found")
    if payload.status is None and payload.notes is None and payload.blocker is None:
        raise ValidationAppError("Nothing to update")
    previous_status = task.status
    note_parts = []
    if payload.status is not None and payload.status != task.status:
        task.status = payload.status
        note_parts.append(f"Status changed from {TASK_STATUS_LABELS.get(previous_status, previous_status)} to {TASK_STATUS_LABELS.get(payload.status, payload.status)}")
        session.add(
            TaskStatusHistory(
                task_pk=task.id,
                from_status=previous_status,
                to_status=payload.status,
                note=(payload.notes or "")[:500],
                changed_by=user_id,
            )
        )
    if payload.notes is not None:
        task.notes = payload.notes.strip()
        if payload.status is None:
            note_parts.append("Notes updated")
    if payload.blocker is not None:
        task.blocker = payload.blocker.strip()
        if payload.status is None:
            note_parts.append("Blocker updated")
    task.updated_at = utcnow()
    if note_parts and payload.status is None:
        session.add(
            TaskStatusHistory(
                task_pk=task.id,
                from_status=previous_status,
                to_status=task.status,
                note="; ".join(note_parts)[:500],
                changed_by=user_id,
            )
        )
    session.flush()
    return task


def task_history(session: Session, task_pk: int) -> list[dict[str, Any]]:
    rows = session.scalars(select(TaskStatusHistory).where(TaskStatusHistory.task_pk == task_pk).order_by(TaskStatusHistory.id.desc()).limit(50))
    return [
        {
            "id": r.id,
            "from_status": r.from_status,
            "to_status": r.to_status,
            "note": r.note,
            "created_at": r.created_at.isoformat() if r.created_at else None,
        }
        for r in rows
    ]
