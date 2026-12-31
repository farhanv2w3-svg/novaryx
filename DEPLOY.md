# NOVARYX deployment

## Live URLs

| Part | URL |
| --- | --- |
| Frontend (Cloudflare Workers) | https://novaryx.farhanv2w3.workers.dev |
| Backend API (Render, free plan) | https://novaryx.onrender.com |
| Backend health | https://novaryx.onrender.com/api/health |
| Backend API docs | https://novaryx.onrender.com/api/docs |

## Connection settings

- Frontend API base URL: `https://novaryx.onrender.com`.
  - Build-time variable: `VITE_API_BASE_URL`.
  - `frontend/.env.production` sets it for every build.
  - In a production build the code also falls back to `https://novaryx.onrender.com` if the variable is missing.
  - Local dev (`npm run dev`) keeps an empty base and uses the Vite proxy (`/api` -> `127.0.0.1:8000`).
- Backend CORS allowed origins:
  - `http://localhost:5173`
  - `http://127.0.0.1:5173`
  - `https://novaryx.farhanv2w3.workers.dev`
  - Set them with the Render environment variable `CORS_ORIGINS` (comma-separated). The code default also lists these three. Do not use `*`.
- Auth uses a bearer token in `localStorage` (`novaryx_token`). No cookies are used, so `allow_credentials` stays `false` and CORS does not need credentials.

## Render cold start

- The free Render service sleeps after about 15 minutes idle and takes about 50 to 60 seconds to wake.
- Frontend: on first load, and before any request after 4 minutes idle, it checks `GET /api/health` with a short probe. If the server is asleep it shows the "Waking the server… / Server is waking, please wait" overlay, waits for health (up to 100 s), and then sends the request. The overlay also blocks the page while the clicked button stays disabled.
- Frontend requests use a 120 second timeout. On a network error, timeout, or a bare Render 502/503/504 page, it wakes the server and retries the request once. Real JSON errors from the API (for example 401 or a 503 `orchestrator_unavailable`) are not retried as cold starts.
- Backend AI calls: every LLM call goes through the router. The normal timeout is 120 s (`LLM_TIMEOUT_SECONDS`, default 120). The first successful call after server start, or after 10 minutes idle (`LLM_COLD_START_IDLE_SECONDS`), uses the cold-start timeout of 150 s (`LLM_COLD_START_TIMEOUT_SECONDS`). Timeouts and connection resets are classified as retryable and retried with backoff (at most 2 retries, then fallback to the next provider).
- Tests: `backend/tests/test_cold_start_timeouts.py` checks the default timeouts (>= 120 s), the cold-start timeout on first call and after idle, and one retry after a timeout.
- Optional: to keep the API awake during a demo, open https://novaryx.onrender.com/api/health in a tab. No paid cron is used.
- No paid plan is needed.

## After a frontend change

```bash
cd frontend
npm ci
npm run build
npx wrangler deploy
```

The build prints `VITE_API_BASE_URL` only through the bundle; check that `https://novaryx.onrender.com` appears in `dist/assets/*.js`. `frontend/wrangler.toml` uploads `dist/` as a single-page app to the worker `novaryx`. If the owner deploys from the Cloudflare dashboard instead, upload the `frontend/dist` folder.

A ready-to-upload zip is at the project root: `novaryx-frontend-dist.zip`. It contains `wrangler.toml` and `dist/`. Unzip it, then run `npx wrangler deploy` (the token needs Account > Workers Scripts > Edit for this account only; no zone permission).

## Cleanup of test users

```bash
cd backend
.venv\Scripts\python cleanup_test_users.py          # dry run
.venv\Scripts\python cleanup_test_users.py --yes    # delete @novaryx.test users
```

The script only deletes users whose email ends with `@novaryx.test` and their projects, and prints what it removed.

## After a backend change

- Render redeploys the backend from the owner's repo. No frontend rebuild is needed when only the backend changes.
- Keep these Render environment variables: `LLM_MOCK_MODE=false` (live calls), `FREE_ONLY_MODE=true`, `SECRET_KEY`, `CREDENTIAL_ENCRYPTION_KEY` (for personal API Integrations; generate with `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`), `CORS_ORIGINS` (see above), and the existing provider keys. Never commit `.env`.
- After a backend deploy, open `/api/health` once to wake it, then test login and one project.

## Notes

- The database on Render is a local SQLite file. Data is lost when Render recreates the instance unless a persistent disk is added.
- Admin accounts: the first registered user becomes admin. To give another email admin access, set `ADMIN_EMAILS` on Render and register with that email (or log in with an existing admin account).


## No-account access and live progress

- The site opens straight into the agent. The frontend starts a guest session with `POST /api/auth/guest`. Guests can create projects, chat, generate blueprints, tasks and exports. Guests never get admin access.
- Sign in and Create account are optional side buttons. On sign-in, the browser sends the guest token to `POST /api/auth/claim-guest`, and guest projects move into the account.
- History lists saved blueprints by name; a click opens the full blueprint.
- While the pipeline runs, the conversation screen reads real events from `/api/projects/{id}/history` and shows plain step labels (`frontend/src/lib/progress.ts`). A slow-start note appears after 10 seconds while the server wakes and stays until the request answers.
- Backend tests: `cd backend && python -m pytest -q`. Frontend tests: `cd frontend && npm test`. Frontend build: `cd frontend && VITE_API_BASE_URL=https://novaryx.onrender.com npm run build`.
- Admin rules: guest accounts do not count. The first real registered account becomes the administrator. Remove test accounts with `backend/cleanup_test_users.py` (only `@novaryx.test` emails).
