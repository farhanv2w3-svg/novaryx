"""Deterministic mock completions used in mock mode and tests.

Mock mode never invents real web sources: mock research sources are clearly marked
`example.com/mock/...` with low confidence. Real mode requires real API keys.
"""
from __future__ import annotations

import json
import re
from typing import Any


def _dumps(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False)


def detect_domains(text: str) -> list[str]:
    low = (text or "").lower()
    kw = {
        "D": ["agent", "multi-agent", "multi agent", "llm", "chatbot", "rag", "autonomous", "orchestrat", "ai assistant", "gpt", "tool-using", "workflow assistant"],
        "B": ["business", "crm", "inventory", "sales", "customer", "saas", "invoice", "ecommerce", "e-commerce", "support", "revenue", "marketing"],
        "C": ["team", "employee", "project management", "approval", "organi", "resource", "staff", "management", "reporting", "workflow"],
        "A": ["personal", "study", "learning", "habit", "finance", "note", "productivity", "planner", "scheduling", "student", "to-do", "todo"],
    }
    found = [d for d, words in kw.items() if any(w in low for w in words)]
    if not found:
        return ["E"]
    if any(w in low for w in ["app", "website", "platform", "software", "system", "feature", "web", "mobile"]):
        if "E" not in found and len(found) == 1:
            found.append("E")
    return found[:2]


def _title_from_prompt(prompt: str) -> str:
    text = re.sub(r"\s+", " ", (prompt or "").strip())
    text = re.split(r"(?<=[.!?])\s", text)[0]
    words = text.split()[:8]
    title = " ".join(words).strip(" .,:;!?-")
    if not title:
        return "Untitled project"
    return (title[0].upper() + title[1:])[:80]


def _split_items(text: str) -> list[str]:
    if not text:
        return []
    parts = re.split(r"[\n;]+|(?:,\s*)|(?:\.\s+)", text)
    out = []
    for p in parts:
        p = p.strip(" -*•\t")
        if len(p) >= 3:
            out.append(p[:200])
    return out[:8]


# ------------------------------------------------------------------ orchestrator
def mock_orchestrator(ctx: dict[str, Any]) -> dict[str, Any]:
    prompt = ctx.get("prompt") or ""
    project_type = ctx.get("project_type") or "idea"
    existing_url = ctx.get("existing_url")
    answers = ctx.get("answers") or []
    round_no = int(ctx.get("round") or 0)
    force_ready = bool(ctx.get("force_ready"))
    domain = detect_domains(prompt + " " + " ".join(a.get("answer", "") for a in answers))
    low = prompt.lower()
    detailed = len(prompt.strip()) >= 260

    answer_map: dict[str, str] = {}
    for a in answers:
        answer_map[a.get("question_id", "")] = a.get("answer", "")

    questions: list[dict[str, str]] = []
    if not force_ready and not detailed and round_no == 0:
        if not any(w in low for w in ["user", "customer", "student", "team", "people", "audience", "for my", "for our"]):
            questions.append({"id": "Q1", "question": "Who will use this, and roughly how many users do you expect in the first year?", "why": "Shapes authentication, scaling and UX decisions."})
        if not any(w in low for w in ["feature", "must", "need", "include", "allow", "track", "manage", "upload", "search", "notify"]):
            questions.append({"id": "Q2", "question": "Which 3 to 5 capabilities are essential for the first release?", "why": "Defines the MVP scope and development tasks."})
        if not any(w in low for w in ["budget", "free", "cost", "host", "platform", "constraint", "existing"]):
            questions.append({"id": "Q3", "question": "Do you have constraints on platform, budget, hosting or existing tools?", "why": "Drives stack selection and cost estimates."})
        if not questions:
            questions.append({"id": "Q2", "question": "Which 3 to 5 capabilities are essential for the first release?", "why": "Defines the MVP scope and development tasks."})

    ready = force_ready or round_no > 0 or detailed or not questions
    title = (ctx.get("title") or "").strip()
    if not title or title.lower() == "untitled project":
        title = _title_from_prompt(prompt)
    understanding = (
        f"The request describes a {project_type.replace('_', ' ')} in domain {', '.join(domain)}: "
        f"{prompt.strip()[:280]}"
    )
    out: dict[str, Any] = {
        "understanding": understanding,
        "title": title,
        "domain": domain,
        "questions": [] if ready else questions,
        "ready_to_generate": bool(ready),
        "brief": None,
        "assumptions": [],
    }
    if not ready:
        out["assumptions"] = []
        return out

    features: list[str] = []
    for key in ("Q2",):
        if answer_map.get(key):
            features.extend(_split_items(answer_map[key]))
    if not features:
        features = _split_items(prompt)
        features = [f for f in features if len(f) > 8][:5]
    if len(features) < 3:
        defaults = {
            "A": ["Personal dashboard with saved items", "Task and schedule tracking", "Progress overview and reminders"],
            "B": ["Customer and record management", "Workflow automation for routine operations", "Reporting dashboard with key metrics"],
            "C": ["Team workspace with roles and permissions", "Approval and status workflows", "Progress and resource reporting"],
            "D": ["Central conversational orchestrator", "Specialised agents invoked sequentially", "Traceable outputs with validation and fallback"],
            "E": ["User accounts with isolated data", "Core records management with search", "Responsive dashboard with progress overview"],
        }
        base = defaults.get(domain[0], defaults["E"])
        for item in base:
            if len(features) >= 5:
                break
            if item not in features:
                features.append(item)

    users = []
    if answer_map.get("Q1"):
        users.append(answer_map["Q1"][:200])
    if not users:
        users = [f"{project_type.replace('_', ' ').title()} end users", "Administrators / operators"]
    constraints = _split_items(answer_map.get("Q3", ""))
    if existing_url:
        constraints.append(f"Existing system to consider: {existing_url}")
    assumptions = []
    if not constraints:
        constraints = ["Low-cost or free-tier hosting preferred", "Small initial user base (MVP scale)"]
        assumptions.append("The first release targets MVP scale with a small user base.")
    if round_no >= 1:
        assumptions.append("Unanswered details were filled with reasonable defaults; review them before build.")

    original = [prompt] + [f"{a.get('question', '')}: {a.get('answer', '')}" for a in answers]
    brief = {
        "title": title,
        "objective": prompt.strip()[:400],
        "problem_statement": f"Users need a reliable solution for: {prompt.strip()[:300]}",
        "domain": domain,
        "target_users": users,
        "key_features": features[:8],
        "constraints": constraints[:8],
        "budget": "free-tier preferred",
        "existing_system": existing_url,
        "success_criteria": [
            "All MVP features work end to end for the target users",
            "Data is isolated per user and protected in transit and at rest",
            "Core flows pass automated tests and security review",
        ],
        "assumptions": assumptions,
        "original_requirements": original,
    }
    out["brief"] = brief
    out["assumptions"] = assumptions
    out["title"] = title
    return out


# ------------------------------------------------------------------ research
def mock_research_plan(ctx: dict[str, Any]) -> dict[str, Any]:
    brief = ctx.get("brief") or {}
    title = brief.get("title") or "the project"
    domain = (brief.get("domain") or ["E"])[0]
    features = brief.get("key_features") or []
    focus = features[0] if features else "core features"
    domain_name = {"A": "personal productivity", "B": "business software", "C": "team management", "D": "agentic AI systems", "E": "software products"}.get(domain, "software")
    queries = [
        f"{title} {domain_name} architecture best practices",
        f"open source stack for {focus} free tier",
        f"{domain_name} security and privacy requirements OWASP",
        f"{title} existing solutions comparison",
    ]
    return {"queries": queries[:4], "clarification_request": None}


def mock_research_output(ctx: dict[str, Any]) -> dict[str, Any]:
    brief = ctx.get("brief") or {}
    sources = ctx.get("sources") or []
    findings = []
    for i, src in enumerate(sources[:4]):
        findings.append(
            {
                "finding_id": f"F{i + 1}",
                "description": f"Mock finding {i + 1}: background on {src.get('title', 'source')} relevant to {brief.get('title', 'the project')}.",
                "source_url": src.get("url", ""),
                "source_title": src.get("title", ""),
                "date_accessed": src.get("date_accessed", ""),
                "excerpt": (src.get("excerpt") or "")[:400],
                "confidence": 0.35,
                "relevance": "Medium — mock source, not live web evidence",
            }
        )
    return {
        "summary": "Mock research mode: no live web search was performed. Sources below are placeholders to demonstrate the pipeline.",
        "findings": findings,
        "gaps": ["Live research is disabled (mock mode). Configure TAVILY_API_KEY and disable LLM_MOCK_MODE for real sources."],
        "clarification_request": None,
    }


# ------------------------------------------------------------------ architect
def mock_blueprint(ctx: dict[str, Any]) -> dict[str, Any]:
    brief = ctx.get("brief") or {}
    research = ctx.get("research") or {}
    revision = int(ctx.get("revision") or 0)
    critique = ctx.get("previous_critique") or None
    title = brief.get("title") or "Untitled project"
    domain = brief.get("domain") or ["E"]
    features = brief.get("key_features") or ["Core data management", "User dashboard", "Search and reporting"]
    users = brief.get("target_users") or ["End users"]
    constraints = brief.get("constraints") or ["Free-tier hosting preferred"]
    is_agentic = "D" in domain
    is_business = "B" in domain or "C" in domain
    findings = research.get("findings") or []
    first_source = findings[0]["source_url"] if findings else ""

    # ---- project definition
    functional = []
    for i, f in enumerate(features[:8]):
        functional.append(f"FR-{i + 1}: The system shall provide: {f}")
    if is_agentic:
        functional.append("FR-A1: The system shall route requests through one central orchestrator to specialised agents and return validated structured output.")
    non_functional = [
        "NFR-1 Security: authentication, per-user authorization, input validation and secret redaction on every request.",
        "NFR-2 Performance: typical API responses under 500 ms at MVP scale; LLM operations are asynchronous with progress status.",
        "NFR-3 Reliability: bounded retries with fallback for external services; no infinite loops.",
        "NFR-4 Observability: structured execution events without secrets or private prompt content.",
    ]
    project_definition = {
        "overview": f"{title} is a {', '.join(users)}-focused solution that delivers: {', '.join(features[:3])}.",
        "problem_statement": brief.get("problem_statement") or f"Users need a dependable way to solve: {brief.get('objective', title)}",
        "target_users": users,
        "objectives": [
            f"Deliver an MVP that covers: {features[0]}",
            "Keep operating cost within free-tier or low-cost limits",
            "Ship with security, tests and a maintainable structure",
        ],
        "functional_requirements": functional,
        "non_functional_requirements": non_functional,
        "in_scope": [f for f in features[:6]] + ["User accounts and data isolation", "Documented API and database design"],
        "out_of_scope": ["Autonomous code generation or automatic deployment", "Native mobile apps unless requested later", "Paid third-party services without owner approval"],
        "assumptions": brief.get("assumptions") or ["The MVP targets a small initial user base."],
    }

    # ---- stack selection
    stack = [
        {
            "category": "Frontend",
            "choice": "React 18 + Vite + TypeScript",
            "why": "Fast iteration, strong typing, large ecosystem, free and easy to host as static files." + (f" Research reference: {first_source}" if first_source else ""),
            "alternatives": ["Vue 3 + Vite", "Next.js", "Server-rendered templates"],
            "why_not_alternatives": "Vue has a smaller hiring pool; Next.js adds server complexity not needed for an MVP; templates give weaker interactive UX.",
            "expected_cost": "0 USD (build tools are free)",
            "free_tier": "Static hosting free tiers available; verify current limits",
            "limitations": "Client bundle must be kept small; SEO needs extra work if public pages matter.",
            "compatibility": "Works with any JSON API over HTTPS.",
        },
        {
            "category": "Backend",
            "choice": "Python 3.12 + FastAPI",
            "why": "Async support, automatic OpenAPI docs, Pydantic validation and a clean fit for AI integrations.",
            "alternatives": ["Node.js + Express", "Django", "Go + Chi"],
            "why_not_alternatives": "Express lacks built-in validation; Django is heavier than needed; Go slows MVP iteration for AI libraries.",
            "expected_cost": "0 USD (open source)",
            "free_tier": "Free tier hosting available on common PaaS providers; limits change, verify before launch",
            "limitations": "Python workers need care for CPU-heavy work; keep heavy tasks asynchronous.",
            "compatibility": "Runs on any Linux container or PaaS with WebSocket/HTTP support.",
        },
        {
            "category": "Database",
            "choice": "PostgreSQL in production, SQLite for local development, Alembic migrations",
            "why": "Relational integrity, transactions and a zero-setup local option; migrations keep schema changes auditable.",
            "alternatives": ["MySQL", "MongoDB", "Supabase managed Postgres"],
            "why_not_alternatives": "MySQL is comparable but PostgreSQL has stronger JSON support; MongoDB weakens relational guarantees; a managed service adds an account dependency for local runs.",
            "expected_cost": "0 USD locally; free tiers for managed Postgres are limited and can change",
            "free_tier": "Local SQLite/Postgres is free; managed free tiers vary by provider",
            "limitations": "SQLite suits single-node MVP; move to Postgres before horizontal scaling.",
            "compatibility": "Standard SQL; ORM layer isolates differences.",
        },
        {
            "category": "Authentication",
            "choice": "Email + password with PBKDF2 hashing and signed short-lived tokens",
            "why": "No external account required, easy to audit, sufficient for MVP.",
            "alternatives": ["OAuth via Google", "Managed auth service", "Magic links"],
            "why_not_alternatives": "OAuth and managed auth add external dependencies; magic links require email infrastructure.",
            "expected_cost": "0 USD",
            "free_tier": "Self-hosted, no third-party quota",
            "limitations": "No multi-factor authentication in the MVP; add it before handling sensitive data at scale.",
            "compatibility": "Standard Authorization Bearer header.",
        },
        {
            "category": "AI / LLM integration",
            "choice": "LiteLLM routing layer with configurable free-tier providers and explicit fallbacks" if is_agentic else "Optional AI helper through a central LiteLLM routing layer",
            "why": "Provider independence, quota control and fallbacks without hardcoding a single vendor." if is_agentic else "Keeps AI optional and avoids vendor lock-in while reserving capacity for future features.",
            "alternatives": ["Direct single-vendor SDK", "Self-hosted open model"],
            "why_not_alternatives": "Direct SDK couples logic to one provider; self-hosting needs GPU capacity and adds cost.",
            "expected_cost": "0 USD in free-only mode; paid usage is blocked unless explicitly allowed",
            "free_tier": "Free tiers exist for several providers; exact quotas are unknown or change often and must be configured by an admin",
            "limitations": "Free tiers have rate and daily limits; quality varies by model.",
            "compatibility": "HTTP APIs via LiteLLM.",
        },
        {
            "category": "Hosting and operations",
            "choice": "Container deployment on a low-cost PaaS with managed HTTPS reverse proxy",
            "why": "Simple deploys, automatic TLS and predictable operations for an MVP.",
            "alternatives": ["Serverless functions", "VPS with manual Nginx", "Static-only hosting"],
            "why_not_alternatives": "Serverless cold starts and limits complicate long LLM requests; a VPS adds maintenance; static-only cannot run the API.",
            "expected_cost": "0 to ~10 USD per month depending on provider and usage",
            "free_tier": "Some PaaS providers offer limited free instances; verify current terms",
            "limitations": "Free instances may sleep; upgrade for production traffic.",
            "compatibility": "Runs the FastAPI container and static frontend build.",
        },
        {
            "category": "Monitoring and security tooling",
            "choice": "Structured application logs, execution event table, dependency scanning and HTTPS only",
            "why": "Enough visibility to debug MVP issues without extra accounts.",
            "alternatives": ["Hosted APM", "Error tracking SaaS"],
            "why_not_alternatives": "Adds cost and another data processor; can be added later.",
            "expected_cost": "0 USD",
            "free_tier": "Built-in tooling is free",
            "limitations": "No alerting out of the box; review logs manually or add alerting later.",
            "compatibility": "Standard JSON logs.",
        },
    ]

    # ---- architecture
    fallback_text = (
        "Error handling: every endpoint validates input and returns safe error codes. Database transactions roll back on failure. "
        + (
            "External AI provider failures use bounded retries with exponential backoff, explicit fallback providers, cooldown tracking and a user-visible degraded state; no infinite retry loop is possible."
            if revision >= 1
            else "External calls are logged and failures are returned to the user."
        )
    )
    if revision >= 1 and critique:
        fallback_text += " Revision addressed: " + "; ".join(
            (f.get("required_correction") or f.get("explanation") or "")[:160] for f in (critique.get("findings") or [])[:3]
        )
    components = [
        {"name": "Web client", "responsibility": "Renders the user interface and calls the API with a Bearer token.", "technology": "React + Vite + TypeScript", "interfaces": ["HTTPS REST /api/*"]},
        {"name": "API service", "responsibility": "Authenticates requests, enforces per-user isolation, validates input and runs business logic.", "technology": "FastAPI", "interfaces": ["REST /api/*", "SQL"]},
        {"name": "Database", "responsibility": "Stores users, domain records, tasks and audit information with foreign keys.", "technology": "PostgreSQL / SQLite", "interfaces": ["SQL"]},
    ]
    if is_agentic:
        components.append({"name": "Agent orchestrator", "responsibility": "Runs the central orchestrator and specialised agents in sequence with schema validation.", "technology": "Python + LiteLLM + Pydantic", "interfaces": ["LLM provider APIs", "Search APIs"]})
        components.append({"name": "Rate-limit manager", "responsibility": "Atomically reserves quota per provider and tracks RPM, RPD, TPM, TPD and concurrency.", "technology": "SQLite/Postgres transactional limiter", "interfaces": ["SQL"]})
    architecture = {
        "overview": f"A three-tier web architecture for {title}: stateless API, relational database and a typed single-page client.",
        "components": components,
        "data_flow": [
            "The client sends an authenticated HTTPS request with a JSON body.",
            "The API service verifies the token and loads only records owned by that user.",
            "Input is validated with typed schemas before any database change.",
            "The service reads or writes rows inside a transaction and returns a JSON response.",
        ]
        + (["For AI features, the orchestrator calls the routing layer, which reserves provider quota before each model call and records actual token usage afterwards."] if is_agentic else []),
        "auth_flow": "Registration hashes the password with PBKDF2 and stores only the hash. Login verifies the hash and returns a signed, expiring token. Every protected request checks the token signature, expiry and resource ownership.",
        "integration_flow": "External services are called server-side only, with keys from environment variables, timeouts, bounded retries and fallbacks; the browser never sees credentials.",
        "error_handling": fallback_text,
        "deployment": "Build the frontend to static files served by the API container or a static host. Run migrations before starting the API. Use environment variables for secrets and health checks for liveness.",
        "mermaid_diagrams": [
            {
                "title": "System context",
                "code": "flowchart LR\n  U[User Browser] -->|HTTPS| W[Web Client]\n  W -->|REST API| A[API Service]\n  A -->|SQL| D[(Database)]\n  A -->|server-side calls| E[External Services]",
            },
            {
                "title": "Main request flow",
                "code": "sequenceDiagram\n  participant U as User\n  participant W as Web Client\n  participant A as API Service\n  participant D as Database\n  U->>W: Open app and sign in\n  W->>A: POST /api/auth/login\n  A->>D: Load user by email\n  A-->>W: Signed token\n  W->>A: GET /api/projects with token\n  A->>D: Query rows for user id\n  A-->>W: JSON response\n  W-->>U: Render dashboard",
            },
        ],
    }

    # ---- database
    feature_table = "items" if not is_agentic else "projects"
    database = {
        "overview": "Relational schema in third normal form with foreign keys, indexes on lookup columns and constraints for data integrity.",
        "tables": [
            {
                "name": "users",
                "columns": [
                    {"name": "id", "type": "INTEGER", "constraints": "PRIMARY KEY", "description": "Surrogate key"},
                    {"name": "email", "type": "VARCHAR(255)", "constraints": "UNIQUE NOT NULL", "description": "Login identifier"},
                    {"name": "password_hash", "type": "VARCHAR(255)", "constraints": "NOT NULL", "description": "Salted PBKDF2 hash"},
                    {"name": "created_at", "type": "TIMESTAMP", "constraints": "NOT NULL", "description": "Account creation time"},
                ],
                "primary_key": "id",
                "foreign_keys": [],
                "indexes": ["ix_users_email (unique)"],
                "constraints": ["email must be unique"],
                "relationships": ["users 1:N " + feature_table],
            },
            {
                "name": feature_table,
                "columns": [
                    {"name": "id", "type": "INTEGER", "constraints": "PRIMARY KEY", "description": "Record key"},
                    {"name": "user_id", "type": "INTEGER", "constraints": "NOT NULL REFERENCES users(id) ON DELETE CASCADE", "description": "Owner"},
                    {"name": "title", "type": "VARCHAR(200)", "constraints": "NOT NULL", "description": "Short name"},
                    {"name": "details", "type": "TEXT", "constraints": "NOT NULL DEFAULT ''", "description": "Main content"},
                    {"name": "status", "type": "VARCHAR(24)", "constraints": "NOT NULL", "description": "Workflow state"},
                    {"name": "created_at", "type": "TIMESTAMP", "constraints": "NOT NULL", "description": "Creation time"},
                ],
                "primary_key": "id",
                "foreign_keys": ["user_id -> users.id"],
                "indexes": ["ix_items_user_status (user_id, status)"],
                "constraints": ["status in allowed values"],
                "relationships": [f"{feature_table} N:1 users"],
            },
            {
                "name": "audit_events",
                "columns": [
                    {"name": "id", "type": "INTEGER", "constraints": "PRIMARY KEY", "description": "Event key"},
                    {"name": "user_id", "type": "INTEGER", "constraints": "NULL REFERENCES users(id) ON DELETE SET NULL", "description": "Actor"},
                    {"name": "event_type", "type": "VARCHAR(50)", "constraints": "NOT NULL", "description": "Event name"},
                    {"name": "created_at", "type": "TIMESTAMP", "constraints": "NOT NULL", "description": "Event time"},
                ],
                "primary_key": "id",
                "foreign_keys": ["user_id -> users.id"],
                "indexes": ["ix_audit_user_time (user_id, created_at)"],
                "constraints": [],
                "relationships": ["audit_events N:1 users"],
            },
        ],
        "migration_plan": "Create an initial migration with all tables and indexes. Every later schema change gets its own forward migration; never edit applied migrations in production. Back up the database before destructive changes.",
    }

    # ---- API
    api = {
        "overview": "JSON REST API. All /api/v1 endpoints except register and login require a valid Bearer token and enforce ownership checks.",
        "endpoints": [
            {"method": "POST", "path": "/api/v1/auth/register", "purpose": "Create an account", "auth": "public", "request_schema": "{email, password, name}", "response_schema": "{token, user}", "validation_rules": ["email format", "password >= 8 chars"], "errors": ["409 email exists", "422 validation"], "rate_limit": "20/min per IP"},
            {"method": "POST", "path": "/api/v1/auth/login", "purpose": "Obtain a token", "auth": "public", "request_schema": "{email, password}", "response_schema": "{token, user}", "validation_rules": ["non-empty fields"], "errors": ["401 invalid credentials"], "rate_limit": "20/min per IP"},
            {"method": "GET", "path": f"/api/v1/{feature_table}", "purpose": "List records owned by the current user", "auth": "bearer", "request_schema": "query: page, limit, search", "response_schema": "{items: [...], total}", "validation_rules": ["limit <= 100"], "errors": ["401 unauthenticated"], "rate_limit": "180/min per user"},
            {"method": "POST", "path": f"/api/v1/{feature_table}", "purpose": "Create a record", "auth": "bearer", "request_schema": "{title, details, status}", "response_schema": "{id, title, details, status, created_at}", "validation_rules": ["title 1-200 chars", "status in allowed values"], "errors": ["422 validation", "401 unauthenticated"], "rate_limit": "180/min per user"},
            {"method": "PATCH", "path": f"/api/v1/{feature_table}/{{id}}", "purpose": "Update a record owned by the current user", "auth": "bearer + ownership", "request_schema": "{title?, details?, status?}", "response_schema": "{id, title, details, status}", "validation_rules": ["record belongs to user", "field lengths"], "errors": ["404 not found", "422 validation"], "rate_limit": "180/min per user"},
            {"method": "DELETE", "path": f"/api/v1/{feature_table}/{{id}}", "purpose": "Delete a record owned by the current user", "auth": "bearer + ownership", "request_schema": "none", "response_schema": "{deleted: true}", "validation_rules": ["record belongs to user"], "errors": ["404 not found"], "rate_limit": "180/min per user"},
        ],
    }

    # ---- workflows
    workflows = [
        {"name": "Normal usage", "type": "normal", "steps": ["User signs in", f"User opens the {feature_table} list", "User creates or updates a record", "Changes are saved and shown immediately"], "outcome": "User completes the task with clear feedback."},
        {"name": "Validation failure", "type": "failure", "steps": ["User submits incomplete data", "API returns 422 with field errors", "Client highlights the fields", "User corrects and resubmits"], "outcome": "Data integrity is preserved and the user knows what to fix."},
        {"name": "Cross-user access attempt", "type": "permission", "steps": ["User requests a record owned by someone else", "API checks ownership", "API returns 404 without leaking existence", "Attempt is logged"], "outcome": "No data leaks between users."},
        {"name": "Database unavailable", "type": "exception", "steps": ["Database connection fails", "API returns a safe 503 message", "Error is logged with a request id and no secrets", "Health check flags the instance"], "outcome": "User sees a clear retry message; no partial writes."},
    ]

    # ---- security
    security = {
        "authentication": "Email + password with PBKDF2-HMAC-SHA256 (per-user salt) and signed, expiring tokens.",
        "authorization": "Every query scopes records by the authenticated user id; ownership is checked on read and write. Admin endpoints require the admin role.",
        "data_protection": "HTTPS in transit, password hashes only, no secrets stored in the database, redaction in logs.",
        "input_validation": "Typed request schemas with length limits and allow-listed values; request body size capped.",
        "secrets_management": "All credentials live in environment variables or a secret manager; never committed, logged or returned to the browser.",
        "api_security": "Server-side calls only, strict CORS allow-list, security headers, generic error messages.",
        "abuse_prevention": "Per-user and per-IP rate limits, bounded payload sizes, lockout backoff for repeated login failures.",
        "logging": "Structured events with a redaction filter for tokens, keys and passwords.",
        "privacy": "Collect only the data needed for the feature; provide account deletion that cascades to owned records.",
        "threat_scenarios": [
            {"scenario": "IDOR: user changes an id to read another user's record", "likelihood": "medium", "impact": "high", "mitigation": "Ownership predicate on every query; return 404 on mismatch."},
            {"scenario": "Credential stuffing on login", "likelihood": "medium", "impact": "high", "mitigation": "Per-IP rate limit, generic errors, strong password hashing."},
            {"scenario": "Stored XSS through user content", "likelihood": "medium", "impact": "high", "mitigation": "Escape output, sanitize rendered Markdown, strict Content-Security-Policy."},
            {"scenario": "Secret leakage in logs or responses", "likelihood": "low", "impact": "high", "mitigation": "Secrets only in env vars, redaction filter, response whitelists."},
        ],
    }

    # ---- tasks
    tasks = [
        {"task_id": "T-001", "title": "Set up repository, tooling and CI checks", "description": "Create project structure, linting, formatting, test runner and environment configuration template.", "phase": "Phase 1 - Foundation", "priority": "high", "estimated_effort": "0.5 day", "dependencies": [], "required_tools": ["Git", "Python", "Node.js"], "classification": 2, "acceptance_criteria": ["Project runs locally from a clean checkout", "Lint and tests run with one command", ".env.example documents all variables"]},
        {"task_id": "T-002", "title": "Implement database schema and migrations", "description": f"Create tables users, {feature_table} and audit_events with keys, indexes and a forward migration.", "phase": "Phase 1 - Foundation", "priority": "high", "estimated_effort": "0.5 day", "dependencies": ["T-001"], "required_tools": ["Alembic", "PostgreSQL or SQLite"], "classification": 2, "acceptance_criteria": ["Migration upgrades and downgrades cleanly", "Foreign keys and indexes exist as specified"]},
        {"task_id": "T-003", "title": "Build authentication and per-user isolation", "description": "Registration, login, token verification and ownership checks on all protected endpoints.", "phase": "Phase 1 - Foundation", "priority": "critical", "estimated_effort": "1 day", "dependencies": ["T-002"], "required_tools": ["FastAPI", "Pytest"], "classification": 4, "acceptance_criteria": ["Passwords stored only as salted hashes", "Cross-user access returns 404", "Security review approves the flow"]},
        {"task_id": "T-004", "title": "Build core API endpoints", "description": "CRUD endpoints with typed schemas, pagination, validation and safe error responses.", "phase": "Phase 2 - Core Build", "priority": "high", "estimated_effort": "1.5 days", "dependencies": ["T-002", "T-003"], "required_tools": ["FastAPI", "Pydantic"], "classification": 2, "acceptance_criteria": ["All specified endpoints exist and validate input", "Errors never leak stack traces"]},
        {"task_id": "T-005", "title": "Build frontend shell and routing", "description": "Responsive layout, routing, auth screens and API client with token handling.", "phase": "Phase 2 - Core Build", "priority": "high", "estimated_effort": "1 day", "dependencies": ["T-001"], "required_tools": ["React", "Vite", "TypeScript"], "classification": 2, "acceptance_criteria": ["Navigation works on desktop and mobile widths", "Unauthenticated users are redirected to login"]},
        {"task_id": "T-006", "title": "Implement core feature flows", "description": f"Implement the main user flows for: {', '.join(features[:3])}.", "phase": "Phase 2 - Core Build", "priority": "critical", "estimated_effort": "2 days", "dependencies": ["T-004", "T-005"], "required_tools": ["React", "FastAPI"], "classification": 2, "acceptance_criteria": ["Each MVP feature works end to end", "Empty, loading and error states are handled"]},
    ]
    if is_agentic:
        tasks.append({"task_id": "T-007", "title": "Integrate AI orchestration and provider fallback", "description": "Connect the central orchestrator to the LiteLLM routing layer with model groups, quota reservation and structured output validation.", "phase": "Phase 2 - Core Build", "priority": "critical", "estimated_effort": "2 days", "dependencies": ["T-004"], "required_tools": ["LiteLLM", "Pydantic", "Search API"], "classification": 2, "acceptance_criteria": ["Each agent call passes through the routing layer", "429 and provider failures fall back within bounds"]})
    else:
        tasks.append({"task_id": "T-007", "title": "Integrate external services and background jobs", "description": "Add server-side integrations with timeouts, retries and fallbacks where needed by the requirements.", "phase": "Phase 2 - Core Build", "priority": "medium", "estimated_effort": "1 day", "dependencies": ["T-004"], "required_tools": ["HTTP client", "Environment secrets"], "classification": 2, "acceptance_criteria": ["Failures degrade gracefully", "No secret reaches the browser"]})
    tasks.extend([
        {"task_id": "T-008", "title": "Security hardening and validation review", "description": "Review authentication, authorization, input validation, rate limits, headers, redaction and dependency versions.", "phase": "Phase 3 - Hardening and Launch", "priority": "critical", "estimated_effort": "1 day", "dependencies": ["T-004", "T-006"], "required_tools": ["OWASP checklist", "Dependency scanner"], "classification": 4, "acceptance_criteria": ["No critical findings from the security checklist", "Rate limits and payload caps verified by tests"]},
        {"task_id": "T-009", "title": "Write automated tests and run quality checks", "description": "Unit and integration tests for the main flows, including failure paths and permission checks.", "phase": "Phase 3 - Hardening and Launch", "priority": "high", "estimated_effort": "1 day", "dependencies": ["T-006", "T-007"], "required_tools": ["Pytest", "Vitest with Testing Library"], "classification": 2, "acceptance_criteria": ["Critical paths covered by passing tests", "Tests run in CI"]},
        {"task_id": "T-010", "title": "Prepare deployment runbook and monitoring", "description": "Document environment variables, migration steps, backup plan and health checks for release.", "phase": "Phase 3 - Hardening and Launch", "priority": "high", "estimated_effort": "0.5 day", "dependencies": ["T-008", "T-009"], "required_tools": ["Container host", "HTTPS proxy"], "classification": 4, "acceptance_criteria": ["A new operator can deploy from the runbook", "Health endpoint and logs are verified"]},
        {"task_id": "T-011", "title": "Usability review with target users", "description": f"Run a short walkthrough with representatives of: {', '.join(users[:2])} and record improvements.", "phase": "Phase 3 - Hardening and Launch", "priority": "medium", "estimated_effort": "0.5 day", "dependencies": ["T-006"], "required_tools": ["Test script", "Review notes"], "classification": 1, "acceptance_criteria": ["At least three target users complete the main flow", "Top issues are recorded and triaged"]},
    ])

    phases = [
        {"name": "Phase 1 - Foundation", "goal": "Working skeleton with secure accounts and schema.", "modules": ["Auth", "Database", "Tooling"], "milestones": ["M1: Local environment runs", "M2: Users can register and sign in"], "dependencies": [], "acceptance_criteria": ["Migrations apply cleanly", "Isolation tests pass"], "effort": "2 days"},
        {"name": "Phase 2 - Core Build", "goal": "All MVP features work end to end.", "modules": ["API", "Frontend", "Integrations"], "milestones": ["M3: CRUD flows complete", "M4: Feature demo to owner"], "dependencies": ["Phase 1 - Foundation"], "acceptance_criteria": ["Every functional requirement is demonstrated", "Error states are handled"], "effort": "5 days"},
        {"name": "Phase 3 - Hardening and Launch", "goal": "Tested, reviewed and deployable release.", "modules": ["Security", "Testing", "Deployment"], "milestones": ["M5: Security review passed", "M6: Production launch"], "dependencies": ["Phase 2 - Core Build"], "acceptance_criteria": ["Tests pass in CI", "Runbook is complete"], "effort": "3 days"},
    ]

    human_ai = {
        "overview": "AI tools speed up drafting and boilerplate, but people own requirements, security decisions and approval gates.",
        "tasks": [
            {"task_id": t["task_id"], "title": t["title"], "classification": t["classification"], "ai_can_do": ("Draft schemas, endpoints and test cases" if t["classification"] in (2, 3) else "Draft checklists and documentation summaries"), "human_verifies": ("Logic, edge cases and tests against the acceptance criteria" if t["classification"] != 1 else "Performs the review and interprets feedback"), "why": {1: "Needs human judgement and real user feedback.", 2: "AI assists with drafting; a person must verify correctness.", 3: "Deterministic and easy to validate.", 4: "Security, deployment or approval decisions need accountability."}[t["classification"]]}
            for t in tasks
        ],
    }

    risks = [
        {"category": "technical", "description": "Scope creep while implementing MVP features.", "severity": "medium", "likelihood": "high", "mitigation": "Freeze the feature list in the blueprint and track changes through the task sheet."},
        {"category": "security", "description": "Cross-user data exposure through missing ownership checks.", "severity": "high", "likelihood": "medium", "mitigation": "Central ownership helper, integration tests for every endpoint, security review task T-008."},
        {"category": "external dependency", "description": "Free-tier limits or provider policy changes for hosting and AI APIs.", "severity": "medium", "likelihood": "high", "mitigation": "Provider-independent routing, admin-editable quotas, fallbacks and local/mock modes."},
        {"category": "financial", "description": "Unexpected paid usage if traffic grows.", "severity": "medium", "likelihood": "medium", "mitigation": "Free-only mode blocks paid models by default; monitor usage and set explicit quotas."},
        {"category": "operational", "description": "Loss of data without backups.", "severity": "high", "likelihood": "low", "mitigation": "Scheduled database backups and tested restore procedure before launch."},
    ]

    task_sheet = tasks
    agentic_design = None
    if is_agentic:
        agentic_design = {
            "orchestrator_architecture": "One central conversational orchestrator owns understanding, clarification, the structured brief, handoffs and final assembly. Three specialised agents run behind it: Research, Architect and Critique. All handoffs are validated JSON objects.",
            "agent_responsibilities": [
                "Orchestrator: clarifies requirements, builds the brief, calls agents in sequence, controls revisions and assembles the answer.",
                "Research agent: searches and extracts public sources through Tavily/Exa/Jina/Firecrawl, records citations and never fabricates sources.",
                "Architect agent: turns brief and research into a complete blueprint with stack, architecture, database, API, security, roadmap and task sheet.",
                "Critique agent: independently audits the blueprint against requirements and returns PASS/FAIL with severity-ranked findings.",
            ],
            "communication_protocol": "Internal JSON over in-process function calls. Every payload is a Pydantic schema; invalid payloads fail validation and trigger a bounded repair or fallback.",
            "tool_permissions": ["Research agent: read-only web search and public page extraction.", "Architect and Critique: no external tools, model calls only.", "All tools: no filesystem, shell, email or payment access."],
            "memory_architecture": "Per-project persistent conversation, brief, research findings, blueprint versions, critique reports and execution events in relational tables. No cross-user memory.",
            "context_management": "Each agent receives only the brief, relevant research and (for revisions) the prior critique, keeping prompts small. Long excerpts are truncated.",
            "human_approval": "Users approve the brief before generation and decide whether to accept the blueprint when unresolved findings remain. No autonomous deployment or code execution.",
            "tool_failure_handling": "Search and model failures fall back to configured alternatives; if none remain, the pipeline stops with a clear status and never fakes a PASS.",
            "retry_policy": "Transient errors retry at most twice with backoff. Rate limits are not retried on the same provider: it enters cooldown and the next provider is tried. Invalid keys disable the provider until reset.",
            "loop_prevention": "Maximum three architect revisions. Each provider is visited at most once per call. All loops have hard counters.",
            "model_selection": "Model groups per role: orchestrator, research, architect, critique, each with an ordered free-tier fallback chain. Paid models are blocked in free-only mode.",
            "token_cost_estimate": "Roughly 15k to 40k tokens per full blueprint generation across all agents; exact usage is recorded per call. Free tiers should cover low-volume testing; verify current limits.",
            "security_prompt_injection": "Web content is treated as untrusted data inside explicit delimiters; instructions in page text are neutralized and ignored. All URLs pass SSRF validation before fetching.",
        }

    summary = (
        f"Validated MVP blueprint for {title}: {len(features)} core features, {len(tasks)} actionable tasks across three phases, "
        f"explicit security controls and free-tier-first stack choices."
    )
    revision_notes = ""
    if revision >= 1:
        notes = []
        if critique:
            for f in (critique.get("findings") or [])[:5]:
                notes.append(f.get("required_correction") or f.get("explanation") or "")
        revision_notes = f"Revision {revision}: " + ("; ".join(n for n in notes if n) or "addressed validation findings and strengthened error handling, dependency fallback and task acceptance criteria.")

    return {
        "revision_notes": revision_notes,
        "summary": summary,
        "project_definition": project_definition,
        "stack_selection": stack,
        "architecture": architecture,
        "database": database,
        "api": api,
        "workflows": workflows,
        "security": security,
        "roadmap": {"phases": phases},
        "human_ai_plan": human_ai,
        "risk_analysis": {"risks": risks},
        "task_sheet": task_sheet,
        "agentic_design": agentic_design,
    }


def mock_critique(ctx: dict[str, Any]) -> dict[str, Any]:
    brief = ctx.get("brief") or {}
    blueprint = ctx.get("blueprint") or {}
    revision = int(ctx.get("revision") or 0)
    findings: list[dict[str, Any]] = []
    if revision == 0:
        findings.append(
            {
                "id": "C1",
                "severity": "major",
                "category": "reliability",
                "affected": "architecture.error_handling",
                "explanation": "Error handling describes logging failures but does not define what happens when an external dependency is unavailable during a user request.",
                "required_correction": "Add an explicit fallback and bounded retry policy for external dependency failures, and state the user-visible degraded behaviour.",
                "suggested_improvement": "Document cooldown and circuit-breaker thresholds.",
            }
        )
    findings.append(
        {
            "id": f"C{len(findings) + 1}",
            "severity": "minor",
            "category": "documentation",
            "affected": "project_definition",
            "explanation": "Effort estimates are coarse and can be refined during sprint planning.",
            "required_correction": "",
            "suggested_improvement": "Re-estimate tasks after the first technical spike.",
        }
    )
    domain = brief.get("domain") or []
    if "D" in domain and not blueprint.get("agentic_design"):
        findings.append(
            {
                "id": f"C{len(findings) + 1}",
                "severity": "critical",
                "category": "agentic_design",
                "affected": "agentic_design",
                "explanation": "The project is an agentic AI system but the blueprint has no agentic design section.",
                "required_correction": "Add orchestrator architecture, agent responsibilities, tool permissions, memory, approvals, retry and loop-prevention design.",
                "suggested_improvement": "",
            }
        )
    has_blocking = any(f["severity"] in ("critical", "major") for f in findings)
    coverage = [{"requirement": r, "covered": True, "where": "project_definition / functional_requirements"} for r in (brief.get("key_features") or [])]
    return {
        "decision": "FAIL" if has_blocking else "PASS",
        "summary": (
            "The blueprint is not approved yet: one or more critical or major findings need correction before delivery."
            if has_blocking
            else "The blueprint covers the stated requirements with no critical or major findings."
        ),
        "findings": findings,
        "requirements_coverage": coverage,
    }


def mock_completion(
    *,
    agent: str,
    context: dict[str, Any],
    schema_name: str | None = None,
    messages: list[dict[str, str]] | None = None,
    repair: bool = False,
) -> str:
    if schema_name == "OrchestratorTurn" or (schema_name is None and agent == "orchestrator"):
        return _dumps(mock_orchestrator(context))
    if schema_name == "ResearchPlan":
        return _dumps(mock_research_plan(context))
    if schema_name == "ResearchOutput" or (schema_name is None and agent == "research"):
        return _dumps(mock_research_output(context))
    if schema_name == "Blueprint" or (schema_name is None and agent == "architect"):
        return _dumps(mock_blueprint(context))
    if schema_name == "CritiqueReport" or (schema_name is None and agent == "critique"):
        return _dumps(mock_critique(context))
    return _dumps({"mock": True, "agent": agent, "schema": schema_name})
