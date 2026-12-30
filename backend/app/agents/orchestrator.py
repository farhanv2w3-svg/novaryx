"""Central conversational orchestrator logic (prompts + structured brief handling)."""
from __future__ import annotations

import json
from typing import Any, Callable, Optional

from ..config import get_settings
from ..llm.router import LLMRouter
from ..schemas import Brief, OrchestratorTurn, Question
from .prompts import ORCHESTRATOR_SYSTEM


def fallback_brief(prompt: str, title: str, domain: list[str], existing_url: Optional[str], answers: list[dict[str, str]]) -> Brief:
    return Brief(
        title=title or "Untitled project",
        objective=prompt[:400],
        problem_statement=f"Users need a solution for: {prompt[:300]}",
        domain=domain or ["E"],
        target_users=["End users"],
        key_features=["Core data management", "User dashboard", "Search and reporting"],
        constraints=["Free-tier hosting preferred"],
        budget="free-tier preferred",
        existing_system=existing_url,
        success_criteria=["MVP features work end to end", "User data is isolated and secured"],
        assumptions=["Details not provided by the user were filled with reasonable defaults."],
        original_requirements=[prompt] + [f"{a.get('question', '')}: {a.get('answer', '')}" for a in answers],
    )


async def orchestrate_turn(
    router: LLMRouter,
    *,
    prompt: str,
    project_type: str,
    existing_url: Optional[str],
    title: str,
    round_no: int,
    answers: list[dict[str, str]],
    project_id: Optional[int] = None,
    run_id: Optional[str] = None,
    trace: Optional[Callable[[str, str, dict], None]] = None,
) -> OrchestratorTurn:
    settings = get_settings()
    force_ready = round_no >= settings.max_followup_rounds
    context = {
        "prompt": prompt,
        "project_type": project_type,
        "existing_url": existing_url,
        "title": title,
        "round": round_no,
        "answers": answers,
        "force_ready": force_ready,
    }
    payload = dict(context)
    payload["instruction"] = (
        "Round limit reached: finalize the brief now using clearly listed assumptions."
        if force_ready
        else "Decide whether follow-up questions are needed or the brief is ready."
    )
    messages = [
        {"role": "system", "content": ORCHESTRATOR_SYSTEM},
        {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
    ]
    result = await router.complete(
        group="orchestrator",
        agent="orchestrator",
        messages=messages,
        schema=OrchestratorTurn,
        mock_context=context,
        project_id=project_id,
        run_id=run_id,
        trace=trace,
        max_tokens=3000,
    )
    turn: OrchestratorTurn = result.parsed

    # Normalise and enforce invariants in code (never trust model shape blindly).
    turn.questions = [q for q in turn.questions if q.question.strip()][:4]
    turn.title = (turn.title or title or "Untitled project").strip()[:120]
    if not turn.domain:
        turn.domain = ["E"]

    if force_ready and not turn.ready_to_generate:
        turn.ready_to_generate = True
        turn.questions = []
    if turn.ready_to_generate:
        brief = turn.brief or fallback_brief(prompt, turn.title, turn.domain, existing_url, answers)
        brief.title = brief.title or turn.title
        brief.domain = brief.domain or turn.domain
        if not brief.original_requirements:
            brief.original_requirements = [prompt] + [f"{a.get('question', '')}: {a.get('answer', '')}" for a in answers]
        elif prompt not in brief.original_requirements:
            brief.original_requirements.insert(0, prompt)
        if not brief.target_users:
            brief.target_users = ["End users"]
        if not brief.key_features:
            brief.key_features = ["Core data management", "User dashboard"]
        if not brief.assumptions and force_ready and round_no >= 1:
            brief.assumptions = ["Unanswered details were filled with reasonable defaults."]
        turn.brief = brief
        turn.domain = brief.domain
        turn.title = brief.title or turn.title
        turn.questions = []
    else:
        # Not ready: brief must be absent so the user answers first.
        if not turn.questions:
            turn.questions = [Question(id="Q1", question="Which 3 to 5 capabilities are essential for the first release?", why="Defines MVP scope.")]
        turn.brief = None
    return turn


def add_turn_metadata(result_meta: dict[str, Any], result: Any) -> dict[str, Any]:
    meta = dict(result_meta)
    meta.update({"provider": getattr(result, "provider", None), "model": getattr(result, "model", None)})
    return meta
