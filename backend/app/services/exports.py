"""Export builders: Markdown and JSON for blueprints, task sheets, research and validation reports."""
from __future__ import annotations

from typing import Any


def _esc(value: Any) -> str:
    return str(value if value is not None else "").replace("|", "\\|").replace("\n", " ").strip()


def md_table(headers: list[str], rows: list[list[Any]]) -> str:
    if not rows:
        return "_None._"
    out = ["| " + " | ".join(headers) + " |", "| " + " | ".join(["---"] * len(headers)) + " |"]
    for row in rows:
        out.append("| " + " | ".join(_esc(c) for c in row) + " |")
    return "\n".join(out)


def _bullets(items: list[Any]) -> str:
    if not items:
        return "_None._"
    return "\n".join(f"- {item}" for item in items)


def blueprint_to_markdown(bp: dict[str, Any], ctx: dict[str, Any] | None = None) -> str:
    ctx = ctx or {}
    title = ctx.get("title") or bp.get("project_definition", {}).get("overview", "Project")[:60]
    pd = bp.get("project_definition") or {}
    arch = bp.get("architecture") or {}
    db = bp.get("database") or {}
    api = bp.get("api") or {}
    sec = bp.get("security") or {}
    lines: list[str] = []
    lines.append(f"# NOVARYX Blueprint — {title}\n")
    if ctx:
        lines.append(
            f"**Validation status:** {ctx.get('validation_status', 'unknown')}  \n"
            f"**Blueprint version:** {ctx.get('version', 'n/a')}  \n"
            f"**Generated:** {ctx.get('generated_at', '')}  \n"
            f"**Mode:** {ctx.get('mode', 'unknown')}\n"
        )
    if bp.get("summary"):
        lines.append(f"> {bp['summary']}\n")
    if bp.get("revision_notes"):
        lines.append(f"**Revision notes:** {bp['revision_notes']}\n")

    lines.append("## A. Project definition\n")
    lines.append(f"**Overview:** {pd.get('overview', '')}\n")
    lines.append(f"**Problem statement:** {pd.get('problem_statement', '')}\n")
    lines.append("**Target users:**\n" + _bullets(pd.get("target_users") or []) + "\n")
    lines.append("**Objectives:**\n" + _bullets(pd.get("objectives") or []) + "\n")
    lines.append("**Functional requirements:**\n" + _bullets(pd.get("functional_requirements") or []) + "\n")
    lines.append("**Non-functional requirements:**\n" + _bullets(pd.get("non_functional_requirements") or []) + "\n")
    lines.append("**In scope:**\n" + _bullets(pd.get("in_scope") or []) + "\n")
    lines.append("**Out of scope:**\n" + _bullets(pd.get("out_of_scope") or []) + "\n")
    lines.append("**Assumptions:**\n" + _bullets(pd.get("assumptions") or []) + "\n")

    lines.append("## B. Stack selection\n")
    for s in bp.get("stack_selection") or []:
        lines.append(f"### {s.get('category', '')}: {s.get('choice', '')}\n")
        lines.append(f"- **Why:** {s.get('why', '')}")
        lines.append(f"- **Alternatives:** {', '.join(s.get('alternatives') or []) or 'none'}")
        lines.append(f"- **Why not alternatives:** {s.get('why_not_alternatives', '')}")
        lines.append(f"- **Expected cost:** {s.get('expected_cost', 'unknown')}")
        lines.append(f"- **Free tier:** {s.get('free_tier', 'unknown')}")
        lines.append(f"- **Limitations:** {s.get('limitations', '')}")
        lines.append(f"- **Compatibility:** {s.get('compatibility', '')}\n")

    lines.append("## C. System architecture\n")
    lines.append(f"{arch.get('overview', '')}\n")
    lines.append("**Components:**\n")
    for c in arch.get("components") or []:
        lines.append(f"- **{c.get('name', '')}** ({c.get('technology', '')}): {c.get('responsibility', '')}. Interfaces: {', '.join(c.get('interfaces') or []) or 'n/a'}")
    lines.append("\n**Data flow:**\n" + "\n".join(f"{i + 1}. {step}" for i, step in enumerate(arch.get("data_flow") or [])) + "\n")
    lines.append(f"**Auth flow:** {arch.get('auth_flow', '')}\n")
    lines.append(f"**Integration flow:** {arch.get('integration_flow', '')}\n")
    lines.append(f"**Error handling:** {arch.get('error_handling', '')}\n")
    lines.append(f"**Deployment:** {arch.get('deployment', '')}\n")
    for d in arch.get("mermaid_diagrams") or []:
        lines.append(f"### Diagram: {d.get('title', '')}\n")
        lines.append(f"```mermaid\n{d.get('code', '')}\n```\n")

    lines.append("## D. Database design\n")
    lines.append(f"{db.get('overview', '')}\n")
    for t in db.get("tables") or []:
        lines.append(f"### Table: `{t.get('name', '')}`\n")
        lines.append(
            md_table(
                ["Column", "Type", "Constraints", "Description"],
                [[c.get("name", ""), c.get("type", ""), c.get("constraints", ""), c.get("description", "")] for c in t.get("columns") or []],
            )
            + "\n"
        )
        lines.append(f"- **Primary key:** {t.get('primary_key', '')}")
        lines.append(f"- **Foreign keys:** {', '.join(t.get('foreign_keys') or []) or 'none'}")
        lines.append(f"- **Indexes:** {', '.join(t.get('indexes') or []) or 'none'}")
        lines.append(f"- **Constraints:** {', '.join(t.get('constraints') or []) or 'none'}")
        lines.append(f"- **Relationships:** {', '.join(t.get('relationships') or []) or 'none'}\n")
    lines.append(f"**Migration plan:** {db.get('migration_plan', '')}\n")

    lines.append("## E. API specification\n")
    lines.append(f"{api.get('overview', '')}\n")
    for e in api.get("endpoints") or []:
        lines.append(f"### `{e.get('method', '')} {e.get('path', '')}`\n")
        lines.append(f"- **Purpose:** {e.get('purpose', '')}")
        lines.append(f"- **Auth:** {e.get('auth', '')}")
        lines.append(f"- **Request:** {e.get('request_schema', '')}")
        lines.append(f"- **Response:** {e.get('response_schema', '')}")
        lines.append(f"- **Validation:** {'; '.join(e.get('validation_rules') or []) or 'n/a'}")
        lines.append(f"- **Errors:** {'; '.join(e.get('errors') or []) or 'n/a'}")
        lines.append(f"- **Rate limit:** {e.get('rate_limit', 'n/a')}\n")

    lines.append("## F. User workflows\n")
    for w in bp.get("workflows") or []:
        lines.append(f"### {w.get('name', '')} ({w.get('type', '')})\n")
        lines.append("\n".join(f"{i + 1}. {s}" for i, s in enumerate(w.get("steps") or [])) + f"\n\n**Outcome:** {w.get('outcome', '')}\n")

    lines.append("## G. Security and privacy\n")
    for key, label in (
        ("authentication", "Authentication"), ("authorization", "Authorization"), ("data_protection", "Data protection"),
        ("input_validation", "Input validation"), ("secrets_management", "Secrets management"), ("api_security", "API security"),
        ("abuse_prevention", "Abuse prevention"), ("logging", "Logging"), ("privacy", "Privacy"),
    ):
        lines.append(f"- **{label}:** {sec.get(key, '')}")
    lines.append("")
    lines.append("**Threat scenarios:**\n")
    lines.append(
        md_table(
            ["Scenario", "Likelihood", "Impact", "Mitigation"],
            [[t.get("scenario", ""), t.get("likelihood", ""), t.get("impact", ""), t.get("mitigation", "")] for t in sec.get("threat_scenarios") or []],
        )
        + "\n"
    )

    lines.append("## H. Development roadmap\n")
    for p in (bp.get("roadmap") or {}).get("phases", []) or []:
        lines.append(f"### {p.get('name', '')}\n")
        lines.append(f"- **Goal:** {p.get('goal', '')}")
        lines.append(f"- **Modules:** {', '.join(p.get('modules') or [])}")
        lines.append(f"- **Milestones:** {'; '.join(p.get('milestones') or []) or 'none'}")
        lines.append(f"- **Dependencies:** {', '.join(p.get('dependencies') or []) or 'none'}")
        lines.append(f"- **Acceptance criteria:** {'; '.join(p.get('acceptance_criteria') or []) or 'none'}")
        lines.append(f"- **Effort:** {p.get('effort', '')}\n")
    lines.append("### Task sheet\n")
    lines.append(
        md_table(
            ["ID", "Task", "Phase", "Priority", "Effort", "Depends on", "Class"],
            [
                [t.get("task_id", ""), t.get("title", ""), t.get("phase", ""), t.get("priority", ""), t.get("estimated_effort", ""), ", ".join(t.get("dependencies") or []) or "—", t.get("classification", "")]
                for t in bp.get("task_sheet") or []
            ],
        )
        + "\n"
    )
    for t in bp.get("task_sheet") or []:
        lines.append(f"#### {t.get('task_id', '')} — {t.get('title', '')}\n")
        lines.append(f"{t.get('description', '')}\n")
        lines.append(f"- **Priority:** {t.get('priority', '')} | **Effort:** {t.get('estimated_effort', '')} | **Classification:** {t.get('classification', '')}")
        lines.append(f"- **Tools:** {', '.join(t.get('required_tools') or []) or 'n/a'}")
        lines.append(f"- **Dependencies:** {', '.join(t.get('dependencies') or []) or 'none'}")
        lines.append("**Acceptance criteria:**\n" + _bullets(t.get("acceptance_criteria") or []) + "\n")

    lines.append("## I. Human vs AI plan\n")
    hap = bp.get("human_ai_plan") or {}
    lines.append(f"{hap.get('overview', '')}\n")
    lines.append(
        md_table(
            ["Task", "Title", "Class", "AI can do", "Human verifies", "Why"],
            [[h.get("task_id", ""), h.get("title", ""), h.get("classification", ""), h.get("ai_can_do", ""), h.get("human_verifies", ""), h.get("why", "")] for h in hap.get("tasks") or []],
        )
        + "\n"
    )

    lines.append("## J. Risk analysis\n")
    lines.append(
        md_table(
            ["Category", "Risk", "Severity", "Likelihood", "Mitigation"],
            [[r.get("category", ""), r.get("description", ""), r.get("severity", ""), r.get("likelihood", ""), r.get("mitigation", "")] for r in (bp.get("risk_analysis") or {}).get("risks", []) or []],
        )
        + "\n"
    )

    ad = bp.get("agentic_design")
    if ad:
        lines.append("## K. Agentic AI design\n")
        for key, label in (
            ("orchestrator_architecture", "Orchestrator architecture"), ("agent_responsibilities", "Agent responsibilities"),
            ("communication_protocol", "Communication protocol"), ("tool_permissions", "Tool permissions"),
            ("memory_architecture", "Memory architecture"), ("context_management", "Context management"),
            ("human_approval", "Human approval"), ("tool_failure_handling", "Tool failure handling"),
            ("retry_policy", "Retry policy"), ("loop_prevention", "Loop prevention"), ("model_selection", "Model selection"),
            ("token_cost_estimate", "Token / cost estimate"), ("security_prompt_injection", "Prompt-injection security"),
        ):
            val = ad.get(key)
            if isinstance(val, list):
                lines.append(f"**{label}:**\n" + _bullets(val) + "\n")
            else:
                lines.append(f"**{label}:** {val}\n")

    sources = ctx.get("sources") or []
    if sources:
        lines.append("## Research sources\n")
        lines.append(
            md_table(
                ["#", "Title", "URL", "Accessed", "Type", "Provider"],
                [[i + 1, s.get("title", ""), s.get("url", ""), s.get("date_accessed", ""), s.get("source_type", ""), s.get("provider", "")] for i, s in enumerate(sources)],
            )
            + "\n"
        )
    return "\n".join(lines)


def tasks_to_markdown(project_title: str, tasks_payload: dict[str, Any]) -> str:
    prog = tasks_payload.get("progress") or {}
    lines = [f"# Development Task Sheet — {project_title}\n"]
    lines.append(
        f"**Overall progress:** {prog.get('progress_percent', 0)}% ({prog.get('completed', 0)} of {prog.get('total', 0)} tasks completed)\n"
    )
    lines.append(
        f"Not started: {prog.get('not_started', 0)} | In progress: {prog.get('in_progress', 0)} | Blocked: {prog.get('blocked', 0)} | Needs review: {prog.get('needs_review', 0)} | Completed: {prog.get('completed', 0)}\n"
    )
    lines.append(
        md_table(
            ["ID", "Task", "Phase", "Priority", "Effort", "Depends on", "Classification", "Status", "Notes", "Blocker"],
            [
                [
                    t.get("task_id", ""), t.get("title", ""), t.get("phase", ""), t.get("priority", ""), t.get("estimated_effort", ""),
                    ", ".join(t.get("dependencies") or []) or "—", t.get("classification_label", ""), t.get("status_label", ""),
                    t.get("notes", ""), t.get("blocker", ""),
                ]
                for t in tasks_payload.get("tasks") or []
            ],
        )
        + "\n"
    )
    for t in tasks_payload.get("tasks") or []:
        lines.append(f"## {t.get('task_id', '')} — {t.get('title', '')}\n")
        lines.append(f"{t.get('description', '')}\n")
        lines.append(f"- **Status:** {t.get('status_label', '')}")
        lines.append(f"- **Phase:** {t.get('phase', '')} | **Priority:** {t.get('priority', '')} | **Effort:** {t.get('estimated_effort', '')}")
        lines.append(f"- **Classification:** {t.get('classification_label', '')} | **Dependencies:** {', '.join(t.get('dependencies') or []) or 'none'}")
        lines.append(f"- **Required tools:** {', '.join(t.get('required_tools') or []) or 'n/a'}")
        if t.get("notes"):
            lines.append(f"- **Notes:** {t.get('notes')}")
        if t.get("blocker"):
            lines.append(f"- **Blocker:** {t.get('blocker')}")
        lines.append("**Acceptance criteria:**\n" + _bullets(t.get("acceptance_criteria") or []) + "\n")
    return "\n".join(lines)


def research_to_markdown(project_title: str, findings: list[dict[str, Any]], sources: list[dict[str, Any]], summary: str = "", gaps: list[str] | None = None) -> str:
    lines = [f"# Research Report — {project_title}\n"]
    if summary:
        lines.append(f"## Summary\n\n{summary}\n")
    lines.append("## Findings\n")
    if not findings:
        lines.append("_No findings were collected._\n")
    for f in findings:
        lines.append(f"### {f.get('finding_id', '')}: {f.get('description', '')[:120]}\n")
        lines.append(f"- **Description:** {f.get('description', '')}")
        lines.append(f"- **Source:** [{f.get('source_title', '')}]({f.get('source_url', '')})")
        lines.append(f"- **Date accessed:** {f.get('date_accessed', '')}")
        lines.append(f"- **Confidence:** {f.get('confidence', '')}")
        lines.append(f"- **Relevance:** {f.get('relevance', '')}")
        lines.append(f"- **Evidence / excerpt:** {f.get('excerpt', '')}")
        if f.get("mock"):
            lines.append("- **Note:** MOCK source — no live web research was performed.")
        lines.append("")
    lines.append("## Sources\n")
    lines.append(
        md_table(
            ["#", "Title", "URL", "Date accessed", "Type", "Provider", "Mock"],
            [[i + 1, s.get("title", ""), s.get("url", ""), s.get("date_accessed", ""), s.get("source_type", ""), s.get("provider", ""), "yes" if s.get("mock") else "no"] for i, s in enumerate(sources)],
        )
        + "\n"
    )
    if gaps:
        lines.append("## Gaps\n" + _bullets(gaps) + "\n")
    return "\n".join(lines)


def validation_to_markdown(project_title: str, validation_status: str, reports: list[dict[str, Any]], revisions: list[dict[str, Any]], findings: list[dict[str, Any]]) -> str:
    verdict = "PASSED" if validation_status == "passed" else "NOT APPROVED — unresolved findings remain"
    lines = [f"# Validation Report — {project_title}\n"]
    lines.append(f"**Final validation status:** {verdict}\n")
    if validation_status != "passed":
        lines.append("> The Critique and Validation Agent did not approve the final blueprint. Unresolved critical/major findings are listed below.\n")
    lines.append("## Critique reports\n")
    for r in reports:
        lines.append(f"### Blueprint version {r.get('blueprint_version', '')} — {r.get('decision', '')}\n")
        lines.append(f"{r.get('summary', '')}\n")
        for f in r.get("findings") or []:
            lines.append(f"- **[{f.get('severity', '').upper()}] {f.get('id', '')} ({f.get('category', '')})** — {f.get('affected', '')}: {f.get('explanation', '')}")
            if f.get("required_correction"):
                lines.append(f"  - Required correction: {f.get('required_correction')}")
            if f.get("suggested_improvement"):
                lines.append(f"  - Suggested improvement: {f.get('suggested_improvement')}")
        lines.append("")
    if revisions:
        lines.append("## Revision history\n")
        for r in revisions:
            lines.append(f"- v{r.get('from_version', '')} → v{r.get('to_version', '')}: {r.get('changes_summary', '')}")
        lines.append("")
    if validation_status != "passed" and findings:
        lines.append("## Unresolved issues\n")
        for f in findings:
            lines.append(f"- **[{f.get('severity', '').upper()}] {f.get('id', '')}** {f.get('affected', '')}: {f.get('explanation', '')} — required: {f.get('required_correction', '')}")
        lines.append("")
    return "\n".join(lines)
