"""Execution trace helpers: events and agent execution records (no secrets, no raw prompts)."""
from __future__ import annotations

import time
from datetime import datetime, timezone
from typing import Any, Callable, Optional

from ..db import session_scope
from ..models import AgentExecution, AgentOutput, ExecutionEvent
from ..security import redact_obj, redact_text


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def add_event(
    project_id: Optional[int],
    run_id: Optional[str],
    event_type: str,
    stage: str,
    message: str,
    data: Optional[dict[str, Any]] = None,
) -> None:
    with session_scope() as session:
        session.add(
            ExecutionEvent(
                project_id=project_id,
                run_id=run_id,
                event_type=event_type,
                stage=stage,
                message=redact_text(message, 600),
                data_json=redact_obj(data) if data else None,
            )
        )


def make_emitter(project_id: Optional[int], run_id: Optional[str]) -> Callable[[str, str, str, Optional[dict]], None]:
    def emit(event_type: str, stage: str, message: str, data: Optional[dict] = None) -> None:
        add_event(project_id, run_id, event_type, stage, message, data)

    return emit


def start_execution(project_id: int, run_id: str, agent: str, attempt: int = 1) -> int:
    with session_scope() as session:
        ex = AgentExecution(project_id=project_id, run_id=run_id, agent=agent, attempt=attempt, status="running")
        session.add(ex)
        session.flush()
        return ex.id


def finish_execution(
    execution_id: int,
    status: str,
    *,
    provider: Optional[str] = None,
    model: Optional[str] = None,
    started_monotonic: Optional[float] = None,
    error: Optional[str] = None,
    prompt_tokens: Optional[int] = None,
    completion_tokens: Optional[int] = None,
) -> None:
    with session_scope() as session:
        ex = session.get(AgentExecution, execution_id)
        if ex is None:
            return
        ex.status = status
        ex.finished_at = utcnow()
        if provider:
            ex.provider = provider
        if model:
            ex.model = model
        if started_monotonic is not None:
            ex.duration_ms = int((time.monotonic() - started_monotonic) * 1000)
        if error:
            ex.error = redact_text(error, 500)
        if prompt_tokens is not None:
            ex.prompt_tokens = prompt_tokens
        if completion_tokens is not None:
            ex.completion_tokens = completion_tokens


def store_output(project_id: int, execution_id: int, agent: str, output: dict[str, Any]) -> None:
    with session_scope() as session:
        session.add(AgentOutput(project_id=project_id, execution_id=execution_id, agent=agent, output_json=output))
