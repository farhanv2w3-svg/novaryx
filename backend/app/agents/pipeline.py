"""Sequential multi-agent pipeline: Research → Architect → Critique (→ revise, max 3 revisions)."""
from __future__ import annotations

import time
import uuid
from typing import Optional

from ..config import get_settings
from ..db import session_scope
from ..llm.errors import LLMError
from ..llm.router import get_router
from ..models import (
    BlueprintVersion,
    ConversationMessage,
    CritiqueReport as CritiqueReportRow,
    Project,
    ResearchFinding,
    ResearchSource,
    RevisionHistory,
)
from ..schemas import Blueprint, Brief, CritiqueReport, ResearchOutput
from ..security import redact_text
from ..services.tasks import sync_tasks
from ..services.trace import finish_execution, make_emitter, start_execution, store_output
from .architect import run_architect
from .critique import run_critique
from .research_agent import run_research


async def run_pipeline(project_id: int) -> None:
    settings = get_settings()
    router = get_router()
    run_id = uuid.uuid4().hex[:12]
    emit = make_emitter(project_id, run_id)

    with session_scope() as session:
        project = session.get(Project, project_id)
        if project is None:
            return
        project.stage = "generating"
        project.generation_error = None
        brief = Brief.model_validate(project.brief_json)

    emit("pipeline_started", "pipeline", "Blueprint generation started", {"run_id": run_id, "domain": brief.domain})

    try:
        # ------------------------------------------------------------ Agent 1: Research
        emit("research_started", "research", "Research Agent started", {"queries_planned": True})
        exec_id = start_execution(project_id, run_id, "research", 1)
        t0 = time.monotonic()
        try:
            outcome = await run_research(router, brief=brief, project_id=project_id, run_id=run_id, trace=emit)
        except LLMError as exc:
            finish_execution(exec_id, "failed", started_monotonic=t0, error=str(exc))
            raise
        finish_execution(exec_id, "completed", provider=outcome.provider, model=outcome.model, started_monotonic=t0)
        store_output(
            project_id,
            exec_id,
            "research",
            {
                "output": outcome.output.model_dump(),
                "queries": outcome.queries,
                "sources": outcome.sources,
                "provider": outcome.provider,
                "model": outcome.model,
            },
        )

        if outcome.clarification_request and not outcome.output.findings:
            with session_scope() as session:
                project = session.get(Project, project_id)
                project.stage = "clarifying"
                session.add(
                    ConversationMessage(
                        project_id=project_id,
                        role="assistant",
                        kind="question",
                        content="The Research Agent needs more information before designing the blueprint.",
                        data_json={
                            "source": "research",
                            "questions": [q.model_dump() for q in outcome.clarification_request.questions],
                            "reason": outcome.clarification_request.reason,
                        },
                    )
                )
            emit("research_clarification", "research", "Research Agent requested clarification", {"reason": outcome.clarification_request.reason})
            return

        with session_scope() as session:
            for src in outcome.sources:
                session.add(
                    ResearchSource(
                        project_id=project_id,
                        run_id=run_id,
                        url=src["url"],
                        normalized_url=src["normalized_url"],
                        title=src["title"][:500],
                        source_type=src["source_type"],
                        date_accessed=src["date_accessed"],
                        provider=src["provider"],
                        snippet=src.get("excerpt", "")[:1500],
                        mock=bool(src.get("mock")),
                    )
                )
            for f in outcome.output.findings:
                session.add(
                    ResearchFinding(
                        project_id=project_id,
                        run_id=run_id,
                        finding_id=f.finding_id,
                        description=f.description,
                        source_url=f.source_url,
                        source_title=f.source_title,
                        date_accessed=f.date_accessed,
                        excerpt=f.excerpt,
                        confidence=f.confidence,
                        relevance=f.relevance,
                        mock=any(s.get("mock") for s in outcome.sources if s["url"] == f.source_url),
                    )
                )
        emit(
            "research_completed",
            "research",
            f"Research Agent collected {len(outcome.sources)} sources and {len(outcome.output.findings)} findings",
            {
                "provider": outcome.provider,
                "model": outcome.model,
                "queries": outcome.queries,
                "sources": len(outcome.sources),
                "findings": len(outcome.output.findings),
                "dropped_invalid_urls": outcome.dropped_invalid_urls,
                "duplicate_sources": outcome.duplicate_sources,
            },
        )
        research_output: ResearchOutput = outcome.output

        # ------------------------------------------------------------ Agents 2 & 3 loop
        max_revisions = max(0, settings.max_revisions)
        revision = 0
        previous_critique: Optional[CritiqueReport] = None
        previous_blueprint: Optional[Blueprint] = None
        final_status = "unresolved"
        final_blueprint: Optional[Blueprint] = None
        final_report: Optional[CritiqueReport] = None

        while True:
            version = revision + 1
            emit("architect_started", "architect", f"Blueprint Architect started (revision {revision})", {"revision": revision})
            a_exec = start_execution(project_id, run_id, "architect", version)
            a_t0 = time.monotonic()
            try:
                blueprint, a_result = await run_architect(
                    router,
                    brief=brief,
                    research=research_output,
                    revision=revision,
                    previous_critique=previous_critique,
                    previous_blueprint=previous_blueprint,
                    project_id=project_id,
                    run_id=run_id,
                    trace=emit,
                )
            except LLMError as exc:
                finish_execution(a_exec, "failed", started_monotonic=a_t0, error=str(exc))
                raise
            finish_execution(
                a_exec,
                "completed",
                provider=a_result.provider,
                model=a_result.model,
                started_monotonic=a_t0,
                prompt_tokens=a_result.input_tokens,
                completion_tokens=a_result.output_tokens,
            )
            store_output(project_id, a_exec, "architect", {"version": version, "revision_notes": blueprint.revision_notes, "blueprint": blueprint.model_dump()})

            with session_scope() as session:
                existing = session.query(BlueprintVersion).filter(BlueprintVersion.project_id == project_id, BlueprintVersion.version == version).first()
                if existing is not None:
                    existing.run_id = run_id
                    existing.content_json = blueprint.model_dump()
                    existing.is_final = False
                    existing.validation_status = "pending"
                else:
                    session.add(
                        BlueprintVersion(
                            project_id=project_id,
                            run_id=run_id,
                            version=version,
                            content_json=blueprint.model_dump(),
                            is_final=False,
                            validation_status="pending",
                        )
                    )
            emit(
                "architect_completed",
                "architect",
                f"Blueprint Architect produced version {version}",
                {"version": version, "provider": a_result.provider, "model": a_result.model, "revision_notes": blueprint.revision_notes[:400]},
            )

            emit("critique_started", "critique", f"Critique and Validation Agent auditing version {version}", {"version": version})
            c_exec = start_execution(project_id, run_id, "critique", version)
            c_t0 = time.monotonic()
            try:
                report, c_result = await run_critique(
                    router,
                    brief=brief,
                    blueprint=blueprint,
                    research=research_output,
                    revision=revision,
                    project_id=project_id,
                    run_id=run_id,
                    trace=emit,
                )
            except LLMError as exc:
                finish_execution(c_exec, "failed", started_monotonic=c_t0, error=str(exc))
                raise
            finish_execution(
                c_exec,
                "completed",
                provider=c_result.provider,
                model=c_result.model,
                started_monotonic=c_t0,
                prompt_tokens=c_result.input_tokens,
                completion_tokens=c_result.output_tokens,
            )
            store_output(project_id, c_exec, "critique", {"version": version, "report": report.model_dump()})

            blocking = [f for f in report.findings if f.severity in ("critical", "major")]
            with session_scope() as session:
                report_row = CritiqueReportRow(
                    project_id=project_id,
                    run_id=run_id,
                    blueprint_version=version,
                    decision=report.decision,
                    summary=report.summary,
                    findings_json=[f.model_dump() for f in report.findings],
                    requirements_coverage=[c.model_dump() for c in report.requirements_coverage],
                )
                session.add(report_row)
                session.flush()
                report_row_id = report_row.id
                bp_row = session.query(BlueprintVersion).filter(BlueprintVersion.project_id == project_id, BlueprintVersion.version == version).first()
                if bp_row:
                    bp_row.validation_status = "passed" if report.decision == "PASS" else "unresolved"

            emit(
                "critique_completed",
                "critique",
                f"Critique decision for version {version}: {report.decision} ({len(blocking)} blocking findings)",
                {
                    "version": version,
                    "decision": report.decision,
                    "critical": sum(1 for f in report.findings if f.severity == "critical"),
                    "major": sum(1 for f in report.findings if f.severity == "major"),
                    "minor": sum(1 for f in report.findings if f.severity == "minor"),
                    "summary": report.summary,
                    "findings": [
                        {"id": f.id, "severity": f.severity, "affected": f.affected, "explanation": f.explanation[:250]}
                        for f in report.findings
                    ],
                },
            )

            if report.decision == "PASS":
                final_status = "passed"
                final_blueprint = blueprint
                final_report = report
                emit("validation_passed", "validation", f"Blueprint version {version} passed validation", {"version": version})
                break

            if revision >= max_revisions:
                final_status = "unresolved"
                final_blueprint = blueprint
                final_report = report
                emit(
                    "validation_unresolved",
                    "validation",
                    f"Blueprint version {version} still has unresolved findings after {revision} revision(s); it is NOT approved",
                    {"version": version, "remaining_blocking": len(blocking)},
                )
                break

            changes = "; ".join((f.required_correction or f.explanation)[:180] for f in blocking[:5])
            with session_scope() as session:
                session.add(
                    RevisionHistory(
                        project_id=project_id,
                        run_id=run_id,
                        from_version=version,
                        to_version=version + 1,
                        critique_report_id=report_row_id,
                        changes_summary=changes[:1500],
                    )
                )
            emit(
                "revision_requested",
                "validation",
                f"Validation failed for version {version}; returning critique to the Architect for revision {revision + 1}",
                {"from_version": version, "to_version": version + 1, "blocking_findings": len(blocking)},
            )
            previous_critique = report
            previous_blueprint = blueprint
            revision += 1

        assert final_blueprint is not None and final_report is not None

        # ------------------------------------------------------------ Finalize
        with session_scope() as session:
            project = session.get(Project, project_id)
            versions = list(session.query(BlueprintVersion).filter(BlueprintVersion.project_id == project_id).order_by(BlueprintVersion.version))
            for v in versions:
                v.is_final = v.version == revision + 1
            project.stage = "completed"
            project.validation_status = final_status
            project.generation_error = None
            sync_tasks(session, project_id, final_blueprint.task_sheet)
        emit(
            "pipeline_completed",
            "pipeline",
            f"Blueprint generation completed with validation status: {final_status}",
            {"run_id": run_id, "validation_status": final_status, "final_version": revision + 1, "revisions": revision},
        )
    except Exception as exc:  # noqa: BLE001 - pipeline must always leave a safe terminal state
        safe_error = redact_text(str(exc), 500) or type(exc).__name__
        with session_scope() as session:
            project = session.get(Project, project_id)
            if project is not None:
                project.stage = "failed"
                project.generation_error = safe_error
        emit("pipeline_failed", "pipeline", f"Blueprint generation failed: {safe_error}", {"error_type": type(exc).__name__})
