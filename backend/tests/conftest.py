"""Shared pytest setup: isolated SQLite database per test, mock mode, no real API keys."""
from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

SECRET_ENV_NAMES = [
    "GEMINI_API_KEY",
    "GROQ_API_KEY",
    "OPENROUTER_API_KEY",
    "CLOUDFLARE_API_TOKEN",
    "CLOUDFLARE_ACCOUNT_ID",
    "TAVILY_API_KEY",
    "EXA_API_KEY",
    "JINA_API_KEY",
    "FIRECRAWL_API_KEY",
    "COHERE_API_KEY",
    "NVIDIA_NIM_API_KEY",
]

# Make sure developer credentials never leak into tests.
for _name in SECRET_ENV_NAMES:
    os.environ.pop(_name, None)
TEST_CREDENTIAL_KEY = "MDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDA="
os.environ["CREDENTIAL_ENCRYPTION_KEY"] = TEST_CREDENTIAL_KEY
os.environ["SECRET_KEY"] = "test-secret-key-for-tests"
os.environ["LLM_MOCK_MODE"] = "true"
os.environ["FREE_ONLY_MODE"] = "true"
os.environ["MOCK_RESEARCH_WHEN_NO_KEY"] = "true"
os.environ["USER_RATE_LIMIT_PER_MIN"] = "10000"
os.environ["AUTH_RATE_LIMIT_PER_MIN"] = "10000"

LONG_PROMPT = (
    "Build a multi-agent research assistant for small consulting teams. It must let users upload briefs, "
    "plan research questions, search public sources, write cited summaries and flag low-confidence claims for human review. "
    "Include role-based access, an approval step before final reports are exported, usage limits on AI providers, and a dashboard "
    "that tracks progress and open issues. Budget is limited to free-tier services and the team has basic Python and JavaScript skills."
)


def configure_env(monkeypatch, tmp_path, **extra: str) -> Path:
    data = tmp_path / "data"
    data.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("NOVARYX_DATA_DIR", str(data))
    monkeypatch.setenv("NOVARYX_DB_PATH", str(data / "test.db"))
    monkeypatch.setenv("LLM_MOCK_MODE", "true")
    monkeypatch.setenv("FREE_ONLY_MODE", "true")
    monkeypatch.setenv("MOCK_RESEARCH_WHEN_NO_KEY", "true")
    monkeypatch.setenv("SECRET_KEY", "test-secret-key-for-tests")
    monkeypatch.setenv("CREDENTIAL_ENCRYPTION_KEY", TEST_CREDENTIAL_KEY)
    monkeypatch.setenv("USER_RATE_LIMIT_PER_MIN", "10000")
    monkeypatch.setenv("AUTH_RATE_LIMIT_PER_MIN", "10000")
    for name in SECRET_ENV_NAMES:
        monkeypatch.delenv(name, raising=False)
    for key, value in extra.items():
        monkeypatch.setenv(key, value)
    return data


def reset_app_state():
    from app.config import reload_settings
    from app.db import reset_database_state
    from app.llm.router import reset_router
    from app.middleware import user_rate_limiter
    from app.rate_limit.manager import reset_rate_limit_manager

    reload_settings()
    reset_database_state()
    reset_rate_limit_manager()
    reset_router()
    user_rate_limiter.reset()


@pytest.fixture
def app_env(monkeypatch, tmp_path):
    configure_env(monkeypatch, tmp_path)
    reset_app_state()
    from app.db import run_migrations
    from app.seed import seed_providers

    run_migrations()
    seed_providers()
    return tmp_path


@pytest.fixture
def client(app_env):
    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app) as test_client:
        yield test_client


def register(client, email: str = "owner@example.com", password: str = "password123", name: str = "Owner") -> dict:
    res = client.post("/api/auth/register", json={"email": email, "password": password, "name": name})
    assert res.status_code == 201, res.text
    return {"Authorization": f"Bearer {res.json()['token']}"}


def create_project(client, headers: dict, prompt: str = LONG_PROMPT, **extra):
    body = {"prompt": prompt, **extra}
    res = client.post("/api/projects", json=body, headers=headers)
    assert res.status_code == 201, res.text
    return res.json()


def make_ready_project(client, headers: dict, prompt: str = LONG_PROMPT) -> dict:
    project = create_project(client, headers, prompt)
    assert project["stage"] == "ready", f"expected ready project, got {project['stage']} questions={project['pending_questions']}"
    return project


def generate(client, headers: dict, project_id: int) -> dict:
    res = client.post(f"/api/projects/{project_id}/generate", headers=headers)
    assert res.status_code == 202, res.text
    res2 = client.get(f"/api/projects/{project_id}", headers=headers)
    assert res2.status_code == 200
    return res2.json()
