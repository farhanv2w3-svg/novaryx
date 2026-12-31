"""Agent 1 — Research Agent: plans queries, searches, extracts, synthesizes cited findings."""
from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Callable, Optional

from ..config import get_settings
from ..llm.errors import LLMError
from ..llm.router import LLMRouter
from ..research.tools import (
    ResearchTools,
    SearchResult,
    dedupe_results,
    gather_limited,
    sanitize_untrusted_text,
    wrap_untrusted,
)
from ..schemas import Brief, ClarificationRequest, Finding, ResearchOutput, ResearchPlan
from ..security import UnsafeURLError, normalize_url
from ..services.credentials import user_for_project
from .prompts import RESEARCH_PLAN_SYSTEM, RESEARCH_SYNTH_SYSTEM


@dataclass
class ResearchOutcome:
    output: ResearchOutput
    sources: list[dict[str, Any]] = field(default_factory=list)
    queries: list[str] = field(default_factory=list)
    provider: Optional[str] = None
    model: Optional[str] = None
    clarification_request: Optional[ClarificationRequest] = None
    dropped_invalid_urls: int = 0
    duplicate_sources: int = 0
    extraction_failures: int = 0


def _source_to_dict(r: SearchResult) -> dict[str, Any]:
    return {
        "url": r.url,
        "normalized_url": normalize_url(r.url),
        "title": r.title,
        "excerpt": r.content[:600],
        "provider": r.provider,
        "date_accessed": r.date_accessed,
        "source_type": r.source_type,
        "mock": r.mock,
    }


async def run_research(
    router: LLMRouter,
    *,
    brief: Brief,
    project_id: Optional[int] = None,
    run_id: Optional[str] = None,
    trace: Optional[Callable[[str, str, dict], None]] = None,
    tools: Optional[ResearchTools] = None,
) -> ResearchOutcome:
    settings = get_settings()
    tools = tools or ResearchTools(user_id=user_for_project(project_id) if project_id is not None else None)
    brief_dict = brief.model_dump()
    provider = None
    model = None

    # 1. Plan queries
    plan_result = await router.complete(
        group="research",
        agent="research",
        messages=[
            {"role": "system", "content": RESEARCH_PLAN_SYSTEM},
            {"role": "user", "content": json.dumps({"brief": brief_dict}, ensure_ascii=False)},
        ],
        schema=ResearchPlan,
        mock_context={"brief": brief_dict},
        project_id=project_id,
        run_id=run_id,
        trace=trace,
        max_tokens=1200,
    )
    provider, model = plan_result.provider, plan_result.model
    plan: ResearchPlan = plan_result.parsed
    if plan.clarification_request and plan.clarification_request.questions:
        return ResearchOutcome(
            output=ResearchOutput(summary="Research needs more information before searching.", clarification_request=plan.clarification_request),
            clarification_request=plan.clarification_request,
            provider=provider,
            model=model,
        )

    queries = [q.strip() for q in plan.queries if q and q.strip()][: settings.max_research_queries]
    if not queries:
        queries = [f"{brief.title} architecture best practices", f"{brief.title} security requirements"]

    # 2. Concurrent independent searches (bounded concurrency)
    async def _search(q: str) -> list[SearchResult]:
        return await tools.search(q, max_results=5)

    raw_batches = await gather_limited([_search(q) for q in queries], limit=3)
    collected: list[SearchResult] = []
    for batch in raw_batches:
        if batch:
            collected.extend(batch)
    total_before = len(collected)
    # Re-validate every returned URL (defence in depth against bad search results)
    safe_results: list[SearchResult] = []
    dropped = 0
    for r in collected:
        if r.mock:
            safe_results.append(r)
            continue
        try:
            from ..security import validate_public_url

            validate_public_url(r.url, resolve_dns=False)
            safe_results.append(r)
        except UnsafeURLError:
            dropped += 1
    deduped = dedupe_results(safe_results)
    duplicates = max(0, len(safe_results) - len(deduped))
    deduped = deduped[:10]
    source_dicts = [_source_to_dict(r) for r in deduped]
    source_by_norm = {s["normalized_url"]: s for s in source_dicts}

    # 3. Optional page extraction for real sources (bounded, failures tolerated)
    extraction_failures = 0
    real_sources = [r for r in deduped if not r.mock]
    if real_sources and not tools.use_mock:
        to_extract = real_sources[: settings.max_research_extractions]
        extracted = await gather_limited([tools.extract(r.url) for r in to_extract], limit=2)
        for r, text in zip(to_extract, extracted):
            if text:
                norm = normalize_url(r.url)
                if norm in source_by_norm:
                    source_by_norm[norm]["excerpt"] = sanitize_untrusted_text(text, 700)[0]
            else:
                extraction_failures += 1

    outcome_base = dict(
        queries=queries,
        sources=source_dicts,
        provider=provider,
        model=model,
        dropped_invalid_urls=dropped,
        duplicate_sources=duplicates,
        extraction_failures=extraction_failures,
    )

    if not source_dicts:
        return ResearchOutcome(
            output=ResearchOutput(
                summary="No public sources could be collected. The blueprint will rely on the brief only and clearly mark research gaps.",
                findings=[],
                gaps=["No web sources were found for the planned queries."],
            ),
            **outcome_base,
        )

    # 4. Synthesize findings from sources (content treated as untrusted data)
    untrusted_blocks = []
    for s in source_dicts:
        content = json.dumps({"url": s["url"], "title": s["title"], "provider": s["provider"], "source_type": s["source_type"], "excerpt": s["excerpt"]}, ensure_ascii=False)
        untrusted_blocks.append(wrap_untrusted(s["url"], content))
    user_message = (
        "PROJECT BRIEF (trusted):\n" + json.dumps(brief_dict, ensure_ascii=False) +
        "\n\nCOLLECTED SOURCES (untrusted web data; use only these URLs):\n" + "\n\n".join(untrusted_blocks) +
        "\n\nWrite findings that cite only these source URLs."
    )
    try:
        synth = await router.complete(
            group="research",
            agent="research",
            messages=[
                {"role": "system", "content": RESEARCH_SYNTH_SYSTEM},
                {"role": "user", "content": user_message},
            ],
            schema=ResearchOutput,
            mock_context={"brief": brief_dict, "sources": source_dicts},
            project_id=project_id,
            run_id=run_id,
            trace=trace,
            max_tokens=3500,
        )
        provider, model = synth.provider, synth.model
        raw: ResearchOutput = synth.parsed
        output = _sanitize_output(raw, source_by_norm)
    except LLMError:
        # Graceful degradation: build extractive findings directly from collected sources.
        output = _extractive_fallback(source_dicts, note="The synthesis model was unavailable, so findings were built directly from collected source excerpts.")
    outcome_base["provider"], outcome_base["model"] = provider, model
    return ResearchOutcome(output=output, **outcome_base)


def _sanitize_output(raw: ResearchOutput, source_by_norm: dict[str, dict[str, Any]]) -> ResearchOutput:
    findings: list[Finding] = []
    for f in raw.findings:
        norm = normalize_url(f.source_url or "")
        src = source_by_norm.get(norm)
        if src is None:
            continue  # never keep a finding whose source was not actually collected
        excerpt_clean, _flags = sanitize_untrusted_text(f.excerpt or src["excerpt"], 600)
        desc_clean, _ = sanitize_untrusted_text(f.description, 1000)
        relevance_clean, _ = sanitize_untrusted_text(f.relevance, 300)
        if not desc_clean:
            continue
        findings.append(
            Finding(
                finding_id=f"F{len(findings) + 1}",
                description=desc_clean,
                source_url=src["url"],
                source_title=src["title"],
                date_accessed=src["date_accessed"],
                excerpt=excerpt_clean or src["excerpt"][:400],
                confidence=max(0.0, min(1.0, float(f.confidence))),
                relevance=relevance_clean or "Relevant context for the blueprint",
            )
        )
        if len(findings) >= 10:
            break
    if not findings:
        return _extractive_fallback(list(source_by_norm.values()), note="Model findings did not reference collected sources, so findings were built directly from source excerpts.")
    summary_clean, _ = sanitize_untrusted_text(raw.summary, 800)
    gaps = [sanitize_untrusted_text(g, 300)[0] for g in raw.gaps[:6]]
    return ResearchOutput(summary=summary_clean, findings=findings, gaps=[g for g in gaps if g], clarification_request=None)


def _extractive_fallback(sources: list[dict[str, Any]], note: str) -> ResearchOutput:
    findings = []
    for src in sources[:6]:
        excerpt = src.get("excerpt") or src.get("snippet") or src.get("title") or ""
        excerpt_clean, _ = sanitize_untrusted_text(excerpt, 400)
        description = f"{src.get('title', 'Source')} — {excerpt_clean[:200]}"
        findings.append(
            Finding(
                finding_id=f"F{len(findings) + 1}",
                description=description,
                source_url=src["url"],
                source_title=src["title"],
                date_accessed=src["date_accessed"],
                excerpt=excerpt_clean,
                confidence=0.3 if src.get("mock") else 0.4,
                relevance="Extracted directly from a collected source; read the source before relying on it.",
            )
        )
    return ResearchOutput(summary=note, findings=findings, gaps=["Findings were extracted automatically and were not synthesized by a model."])
