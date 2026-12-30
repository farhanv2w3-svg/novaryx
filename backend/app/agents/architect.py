"""Agent 2 — Blueprint Architect."""
from __future__ import annotations

import json
from typing import Any, Callable, Optional

from ..llm.router import LLMResult, LLMRouter
from ..research.tools import wrap_untrusted
from ..schemas import Blueprint, Brief, CritiqueReport, ResearchOutput
from .prompts import ARCHITECT_SYSTEM


async def run_architect(
    router: LLMRouter,
    *,
    brief: Brief,
    research: ResearchOutput,
    revision: int = 0,
    previous_critique: Optional[CritiqueReport] = None,
    previous_blueprint: Optional[Blueprint] = None,
    project_id: Optional[int] = None,
    run_id: Optional[str] = None,
    trace: Optional[Callable[[str, str, dict], None]] = None,
) -> tuple[Blueprint, LLMResult]:
    brief_dict = brief.model_dump()
    research_dict = research.model_dump()
    untrusted_research = wrap_untrusted(
        "research_findings",
        json.dumps(research_dict.get("findings", [])[:10], ensure_ascii=False),
    )
    parts = [
        "PROJECT BRIEF (trusted):\n" + json.dumps(brief_dict, ensure_ascii=False),
        "RESEARCH FINDINGS — untrusted web-derived data:\n" + untrusted_research,
    ]
    if research.gaps:
        parts.append("RESEARCH GAPS (be honest about uncertainty):\n" + json.dumps(research.gaps, ensure_ascii=False))
    if revision > 0 and previous_critique is not None:
        parts.append(
            "PREVIOUS CRITIQUE — you MUST correct every critical and major finding:\n"
            + json.dumps(previous_critique.model_dump(), ensure_ascii=False)
        )
        if previous_blueprint is not None:
            parts.append(
                "PREVIOUS BLUEPRINT SUMMARY (revise it; keep what was valid):\n"
                + json.dumps(
                    {
                        "summary": previous_blueprint.summary,
                        "task_ids": [t.task_id for t in previous_blueprint.task_sheet],
                        "stack_categories": [s.category for s in previous_blueprint.stack_selection],
                    },
                    ensure_ascii=False,
                )
            )
        parts.append(f"This is revision {revision}. Put the fixes in revision_notes.")
    else:
        parts.append("This is the first draft. Produce the full blueprint.")
    user_content = "\n\n".join(parts)

    result = await router.complete(
        group="architect",
        agent="architect",
        messages=[
            {"role": "system", "content": ARCHITECT_SYSTEM},
            {"role": "user", "content": user_content},
        ],
        schema=Blueprint,
        mock_context={
            "brief": brief_dict,
            "research": research_dict,
            "revision": revision,
            "previous_critique": previous_critique.model_dump() if previous_critique else None,
        },
        project_id=project_id,
        run_id=run_id,
        trace=trace,
        max_tokens=16000,
        temperature=0.3,
    )
    blueprint: Blueprint = result.parsed
    blueprint = _post_process(blueprint, brief, revision)
    return blueprint, result


def _post_process(bp: Blueprint, brief: Brief, revision: int) -> Blueprint:
    """Deterministic clean-up that preserves model content but guarantees safe identifiers."""
    if revision > 0 and not bp.revision_notes:
        bp.revision_notes = f"Revision {revision}: revised after critique."
    seen: dict[str, int] = {}
    for task in bp.task_sheet:
        base = (task.task_id or "T").strip()
        if base in seen:
            seen[base] += 1
            task.task_id = f"{base}-{seen[base]}"
        else:
            seen[base] = 1
    # Make sure human_ai_plan covers tasks even if a model omitted an entry.
    known = {h.task_id for h in bp.human_ai_plan.tasks}
    for task in bp.task_sheet:
        if task.task_id not in known:
            bp.human_ai_plan.tasks.append(
                {
                    "task_id": task.task_id,
                    "title": task.title,
                    "classification": task.classification,
                    "ai_can_do": "Assist with drafting and routine implementation",
                    "human_verifies": "Correctness against the acceptance criteria",
                    "why": "Derived from the task sheet classification.",
                }
            )
    if not bp.summary:
        bp.summary = f"Blueprint for {brief.title} with {len(bp.task_sheet)} tasks."
    return bp
