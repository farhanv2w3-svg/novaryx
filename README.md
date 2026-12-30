# NOVARYX — Multi-Agent AI Blueprint Architect

NOVARYX turns a rough idea, a problem, a requirement, an existing system or an AI-agent concept into a researched, technically suitable, critically validated implementation blueprint and task sheet.

It is **not** a coding agent. It does not generate application code, build apps or deploy software.

## Architecture

```
Browser (React + Vite + TypeScript SPA)
        │  HTTPS JSON / Bearer token
        ▼
FastAPI backend  ──►  SQLite (WAL) + Alembic migrations
        │
        ├─ Central Orchestrator (conversation, follow-up questions, structured brief)
        │      │
        │      ▼
        │   Research Agent ──► Research tools (Tavily primary; Exa, Jina Reader, Firecrawl optional)
        │      │               └─ SSRF validation + prompt-injection wrapping
        │      ▼
        │   Blueprint Architect (structured Blueprint schema, sections A–J + agentic design)
        │      │
        │      ▼
        │   Critique & Validation Agent (PASS/FAIL; deterministic guards + independent audit)
        │      │  FAIL → back to Architect (max 3 revisions, never a fake PASS)
        │      ▼
        └─ Final blueprint, versions, validation report, task sheet, execution trace, exports
               │
               ▼
        LiteLLM router (model groups: orchestrator, research, architect, critique)
               │  explicit fallback chains, bounded retries, no paid models in free-only mode
               ▼
        Rate-limit & quota manager (atomic reservations, RPM/RPD/TPM/TPD/concurrency,
        cooldowns, provider health, persistent usage, admin-editable quotas)
```

### Stack decisions

| Area | Choice | Why |
| --- | --- | --- |
| Backend | Python 3.12, FastAPI, Pydantic v2, SQLAlchemy 2 | Typed schemas for every agent input/output; async research fan-out |
| LLM routing | LiteLLM (lazy import) behind one central `LLMRouter` | One routing layer, provider-independent agents, configurable model names |
| Database | SQLite (WAL) with Alembic migrations | Runs locally without external accounts; PostgreSQL-ready SQLAlchemy models |
| Rate limiter | SQLite `BEGIN IMMEDIATE` transactional limiter | Atomic across threads and worker processes sharing the DB file; no Redis needed locally |
| Frontend | React 18 + Vite + TypeScript, react-markdown + rehype-sanitize, Mermaid | Clean SPA, sanitized Markdown, diagrams, JSON viewer, exports |
| Auth | Email + password (PBKDF2-HMAC-SHA256), HMAC-signed expiring tokens | No external auth account; strict per-user project isolation |
| Testing | Pytest with mock providers and simulated limits | Complete pipeline, routing and security tests without real credentials |

## Quick start (mock mode, no keys needed)

Requirements: Python 3.12+, Node 20+.

```bash
# 1. Backend dependencies
cd backend
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt

# 2. Frontend build
cd ../frontend
npm install
npm run build

# 3. Start NOVARYX (serves API + built UI on http://localhost:3000)
cd ../backend
.venv/bin/uvicorn app.main:app --host 0.0.0.0 --port 3000
```

Open http://localhost:3000, create the first account (it becomes the administrator), and create a project. Mock mode is on by default: no API keys are needed, and all research sources are clearly labelled mock sources.

For frontend development with hot reload, run `.venv/bin/uvicorn app.main:app --port 8000` in `backend/` and `npm run dev` in `frontend/` (Vite proxies `/api` to port 8000 and runs on http://localhost:5173).

Migrations run automatically on startup. To run them manually: `cd backend && .venv/bin/alembic upgrade head`.

## Submit / fresh setup

This is the exact way to run NOVARYX from a fresh unzip of `novaryx-mvp.zip`.

```bash
# 1. Unzip — the archive contains one folder: novaryx-mvp/
unzip novaryx-mvp.zip
cd novaryx-mvp

# 2. Open the ready .env in the project root and paste your API keys
#    after the `=` on each key line. Save the file.
#    The file already contains every non-secret setting, with LLM_MOCK_MODE=false.
#    Empty key lines are skipped. At least one Brain key (GEMINI_API_KEY,
#    GROQ_API_KEY or OPENROUTER_API_KEY) and TAVILY_API_KEY are recommended.
#    (If you prefer to go offline, set LLM_MOCK_MODE=true. No key is needed then.)
#    On Linux/macOS:  nano .env      On Windows:  notepad .env

# 3. Backend dependencies (Python 3.12+)
cd backend
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt

# 4. Frontend build (Node 20+)
cd ../frontend
npm install
npm run build

# 5. Run NOVARYX (API + built UI on http://localhost:3000)
cd ../backend
.venv/bin/uvicorn app.main:app --host 0.0.0.0 --port 3000
```

On Windows use `.venv\Scripts\pip` and `.venv\Scripts\uvicorn` instead.

Then open http://localhost:3000. The first account you register becomes the administrator. Data is stored in `backend/data/` (created on first start).

The zip contains a ready `.env` with the key lines empty (unless keys were available at packaging time). It contains no real keys, no database and no build output. The app reads `.env` from the project root (the folder that contains `backend/` and `frontend/`), not from `backend/`. Real environment variables take priority over `.env`. `.env` is blocked by `.gitignore`; do not add it to git.

Check that your keys work: log in as admin, open a project, and click **Generate**. See **API Control Centre** for provider health and routing.

## Hosting & Deployment Architecture

NOVARYX uses a **split persistent-backend + edge-frontend** architecture:

- **Frontend (`frontend/dist`) → Cloudflare Workers Assets** (`https://novaryx.farhanv2w3.workers.dev`, global CDN, zero cold starts, free tier, SPA routing via `wrangler.jsonc`, configurable backend URL via `VITE_API_BASE_URL`).
- **Backend (`backend/`) → Persistent Docker Container (Fly.io via `Dockerfile` + `fly.toml`, or Railway/Koyeb)** with a persistent volume at `/app/backend/data` for SQLite WAL + Alembic migrations and `min_machines_running = 1` (no cold starts).

### Why this over Render-free or Serverless (Vercel / Cloudflare Workers)?
- **Render free tier** sleeps after 15 minutes (30–60s cold starts) and uses ephemeral storage, wiping SQLite data.
- **Vercel / Cloudflare Workers serverless** impose short execution timeouts (10–30s) and terminate FastAPI `BackgroundTasks` (our 30–90s Research → Architect → Critique pipeline) while lacking persistent SQLite `BEGIN IMMEDIATE` locks.
- **Trade-off:** A single persistent container keeps SQLite WAL atomic without Redis or managed Postgres; horizontal multi-instance scaling later requires migrating `DATABASE_URL` to PostgreSQL.

### Deploy to Cloudflare Workers Assets + Fly.io

```bash
# 1. Frontend (Cloudflare Workers Assets)
cd frontend
VITE_API_BASE_URL=https://novaryx-api.fly.dev npm run build
cd ..
npx wrangler deploy

# 2. Backend (Fly.io with persistent volume)
fly launch --no-deploy
fly volumes create novaryx_data --size 1 --region sin
fly secrets set SECRET_KEY="$(python -c 'import secrets; print(secrets.token_urlsafe(48))')" \
  GEMINI_API_KEY="..." GROQ_API_KEY="..." OPENROUTER_API_KEY="..." TAVILY_API_KEY="..." \
  CORS_ORIGINS="https://novaryx.farhanv2w3.workers.dev,http://localhost:5173"
fly deploy
```

## Configuration and API keys

Copy `.env.example` to `.env` in the project root and fill in values. Never commit `.env`; it is blocked by `.gitignore`. Secrets are read only from environment variables. They are never stored in the database, returned to the browser or written to logs.

1. Start in mock mode (`LLM_MOCK_MODE=true`) — everything works offline.
2. Add keys for the providers you want.
3. Set `LLM_MOCK_MODE=false` and restart the server.
4. Use **API Control Centre** (admin) to edit quotas, mark a provider paid/free, reorder routing groups, check environment-key presence, and reset provider health. No live call happens until you generate a project.

### Required keys for live mode

| Group | Variable | Essential? | Notes |
| --- | --- | --- | --- |
| Brain | `GEMINI_API_KEY` | Recommended | Primary orchestrator and architect; fallback for research and critique |
| Brain | `GROQ_API_KEY` | Recommended | Primary research and critique |
| Brain | `OPENROUTER_API_KEY` | Recommended | Architect fallback (use a `:free` model) |
| Brain | `CLOUDFLARE_ACCOUNT_ID` + `CLOUDFLARE_API_TOKEN` | Optional | Extra fallback provider (both needed together) |
| Eyes | `TAVILY_API_KEY` | Required for live research | Primary search + extraction |
| Eyes | `EXA_API_KEY` | Optional | Secondary search fallback |
| Eyes | `JINA_API_KEY` | Optional | Page extraction (Jina Reader also works keyless at lower limits) |
| Eyes | `FIRECRAWL_API_KEY` | Optional | Crawling / multi-page extraction |
| Brain (modular) | `COHERE_API_KEY`, `NVIDIA_NIM_API_KEY` | Skippable | Disabled by default; enable in API Control Centre |

At least one Brain provider is needed for live mode; more providers give real fallback. Live research needs `TAVILY_API_KEY` (or `EXA_API_KEY`); without any search key, research falls back to labelled mock sources when `MOCK_RESEARCH_WHEN_NO_KEY=true`.

## Tests and checks

```bash
cd backend && .venv/bin/python -m pytest -q        # 75 tests, mock providers only
cd frontend && npm run typecheck && npm run build
```

Tests use isolated temporary SQLite databases, mock LLM/research providers, fake provider adapters and simulated 429/401/5xx/timeout/quota conditions. No real API is called.

## Main modules

| Path | Responsibility |
| --- | --- |
| `backend/app/llm/router.py` | Central LiteLLM routing: groups, fallbacks, retries, free-only guard, JSON repair |
| `backend/app/llm/providers.py` | LiteLLM provider adapters and error classification |
| `backend/app/llm/mock.py` | Deterministic mock completions (clearly marked mock sources) |
| `backend/app/rate_limit/manager.py` | Rate-limit/quota manager with atomic reservations and persisted usage |
| `backend/app/research/tools.py` | Tavily/Exa/Jina/Firecrawl tools, SSRF-safe fetching, untrusted-content wrapping |
| `backend/app/agents/` | Prompts, orchestrator, research agent, architect, critique + guards, pipeline |
| `backend/app/services/` | Task tracker, exports, execution trace, read serializers |
| `backend/app/routers/` | Auth, projects/conversation, workspace, admin control, settings |
| `backend/app/security.py` | Password hashing, signed tokens, redaction, URL/SSRF validation |
| `backend/app/middleware.py` | Request size limit, security headers/CSP, per-user/IP rate limits |
| `backend/alembic/` | Migration environment + `0001_initial` schema |
| `backend/config/routing.json` | Default provider routing seed (editable at runtime by admins) |
| `frontend/src/pages/` | Dashboard, New Project, Conversation, Research, Blueprint, Architecture, Roadmap, Tasks, Validation, History, API Control Centre, Settings |

## Security notes

- Per-user project isolation on every read/write route; foreign projects return 404.
- Passwords stored as salted PBKDF2-HMAC-SHA256 hashes; tokens are signed and expire.
- Output validation: Pydantic schemas for every agent output; one bounded JSON repair, then fallback.
- Web content is treated as untrusted: script/HTML stripping, zero-width/control-character removal, neutralization of injection phrases, and explicit `<untrusted_web_content trust="none">` delimiters in prompts.
- SSRF protection blocks private, loopback, link-local, metadata, reserved and non-http(s) URLs before any fetch (including Jina/Firecrawl targets).
- Request body size limit (1 MB default), per-user API rate limit and separate auth rate limit, security headers and CSP, generic error responses, redaction of secrets in logs/traces.
- Safe Markdown rendering with rehype-sanitize in the frontend; links are restricted to http(s) and open with `noopener noreferrer nofollow`.
