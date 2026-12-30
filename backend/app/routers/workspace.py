"""Project workspace read routes, task tracker, exports."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import get_current_user, get_owned_project
from ..errors import NotFoundError
from ..models import User
from ..schemas import TaskUpdateRequest
from ..services.exports import research_to_markdown, tasks_to_markdown, validation_to_markdown
from ..services.tasks import task_history, update_task
from ..services.views import blueprint_payload, history_payload, research_payload, tasks_payload, validation_payload

router = APIRouter(prefix="/api/projects", tags=["workspace"])


@router.get("/{project_id}/research")
def get_research(project_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    project = get_owned_project(project_id, user, db)
    return research_payload(db, project.id)


@router.get("/{project_id}/blueprint")
def get_blueprint(project_id: int, version: Optional[int] = Query(default=None, ge=1), user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    project = get_owned_project(project_id, user, db)
    payload = blueprint_payload(db, project, version)
    if payload is None:
        raise NotFoundError("No blueprint has been generated for this project yet")
    return payload


@router.get("/{project_id}/validation")
def get_validation(project_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    project = get_owned_project(project_id, user, db)
    return validation_payload(db, project)


@router.get("/{project_id}/history")
def get_history(project_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    project = get_owned_project(project_id, user, db)
    return history_payload(db, project)


@router.get("/{project_id}/tasks")
def get_tasks(project_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    project = get_owned_project(project_id, user, db)
    payload = tasks_payload(db, project.id)
    payload["validation_status"] = project.validation_status
    return payload


@router.patch("/{project_id}/tasks/{task_id}")
def patch_task(project_id: int, task_id: str, payload: TaskUpdateRequest, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    project = get_owned_project(project_id, user, db)
    task = update_task(db, project.id, task_id, payload, user.id)
    db.commit()
    data = tasks_payload(db, project.id)
    data["updated_task_id"] = task.task_id
    data["validation_status"] = project.validation_status
    return data


@router.get("/{project_id}/tasks/{task_id}/history")
def get_task_history(project_id: int, task_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    project = get_owned_project(project_id, user, db)
    from sqlalchemy import select

    from ..models import DevelopmentTask

    task = db.scalar(select(DevelopmentTask).where(DevelopmentTask.project_id == project.id, DevelopmentTask.task_id == task_id))
    if task is None:
        raise NotFoundError("Task not found")
    return {"task_id": task_id, "history": task_history(db, task.id)}


@router.get("/{project_id}/export/{kind}")
def export_project(project_id: int, kind: str, version: Optional[int] = Query(default=None, ge=1), user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    project = get_owned_project(project_id, user, db)
    slug = "".join(ch if ch.isalnum() else "-" for ch in project.title.lower()).strip("-")[:40] or f"project-{project.id}"
    now = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")

    if kind == "blueprint.md":
        bp = blueprint_payload(db, project, version)
        if bp is None:
            raise NotFoundError("No blueprint has been generated for this project yet")
        body, media, filename = bp["markdown"], "text/markdown; charset=utf-8", f"novaryx-blueprint-{slug}.md"
    elif kind == "blueprint.json":
        bp = blueprint_payload(db, project, version)
        if bp is None:
            raise NotFoundError("No blueprint has been generated for this project yet")
        data = {
            "project": {"id": project.id, "title": project.title, "brief": project.brief_json, "domain": project.domain},
            "blueprint_version": bp["version"],
            "blueprint": bp["blueprint"],
            "validation_status": bp["final_validation_status"],
            "validation": validation_payload(db, project),
            "research": research_payload(db, project.id),
            "tasks": tasks_payload(db, project.id),
            "exported_at": now,
        }
        body, media, filename = json.dumps(data, indent=2, ensure_ascii=False), "application/json", f"novaryx-blueprint-{slug}.json"
    elif kind == "tasks.md":
        tp = tasks_payload(db, project.id)
        body, media, filename = tasks_to_markdown(project.title, tp), "text/markdown; charset=utf-8", f"novaryx-task-sheet-{slug}.md"
    elif kind == "tasks.json":
        tp = tasks_payload(db, project.id)
        body, media, filename = json.dumps(tp, indent=2, ensure_ascii=False), "application/json", f"novaryx-task-sheet-{slug}.json"
    elif kind == "research.md":
        rp = research_payload(db, project.id)
        body, media, filename = research_to_markdown(project.title, rp["findings"], rp["sources"], rp["summary"], rp["gaps"]), "text/markdown; charset=utf-8", f"novaryx-research-report-{slug}.md"
    elif kind == "validation.md":
        vp = validation_payload(db, project)
        body, media, filename = validation_to_markdown(project.title, vp["final_validation_status"], vp["reports"], vp["revisions"], vp["unresolved_findings"]), "text/markdown; charset=utf-8", f"novaryx-validation-report-{slug}.md"
    elif kind == "validation.json":
        vp = validation_payload(db, project)
        body, media, filename = json.dumps(vp, indent=2, ensure_ascii=False), "application/json", f"novaryx-validation-report-{slug}.json"
    else:
        raise NotFoundError("Unknown export type")

    return Response(
        content=body,
        media_type=media,
        headers={"Content-Disposition": f'attachment; filename="{filename}"', "X-Content-Type-Options": "nosniff"},
    )
