"""Application configuration. All secrets come from environment variables (or a local .env)."""
from __future__ import annotations

import os
import secrets
from dataclasses import dataclass, field
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
PROJECT_ROOT = BACKEND_DIR.parent


def _load_dotenv() -> None:
    """Load KEY=VALUE pairs from <project>/.env without overriding real env vars."""
    env_file = PROJECT_ROOT / ".env"
    if not env_file.exists():
        return
    try:
        for raw in env_file.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            key = key.strip()
            value = value.strip().strip('"').strip("'")
            if key and key not in os.environ:
                os.environ[key] = value
    except OSError:
        pass


_load_dotenv()


def _resolve_path(raw: str) -> Path:
    """Resolve a path from .env; relative paths are relative to the project root."""
    path = Path(raw).expanduser()
    return path if path.is_absolute() else (PROJECT_ROOT / path).resolve()


DATA_DIR = _resolve_path(os.environ.get("NOVARYX_DATA_DIR", str(BACKEND_DIR / "data")))


def _bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, str(default)))
    except ValueError:
        return default


def _secret_key() -> str:
    env_key = os.environ.get("SECRET_KEY", "").strip()
    if env_key and env_key != "change-me":
        return env_key
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    key_file = DATA_DIR / "secret.key"
    if key_file.exists():
        return key_file.read_text(encoding="utf-8").strip()
    key = secrets.token_urlsafe(48)
    key_file.write_text(key, encoding="utf-8")
    try:
        os.chmod(key_file, 0o600)
    except OSError:
        pass
    return key


@dataclass
class Settings:
    app_name: str = "NOVARYX"
    data_dir: Path = field(default_factory=lambda: DATA_DIR)
    db_path: Path = field(default_factory=lambda: _resolve_path(os.environ.get("NOVARYX_DB_PATH", str(DATA_DIR / "novaryx.db"))))
    mock_mode: bool = field(default_factory=lambda: _bool("LLM_MOCK_MODE", True))
    free_only_mode: bool = field(default_factory=lambda: _bool("FREE_ONLY_MODE", True))
    mock_research_when_no_key: bool = field(default_factory=lambda: _bool("MOCK_RESEARCH_WHEN_NO_KEY", True))
    secret_key: str = field(default_factory=lambda: _secret_key())
    token_ttl_seconds: int = field(default_factory=lambda: _int("TOKEN_TTL_SECONDS", 7 * 24 * 3600))
    max_request_bytes: int = field(default_factory=lambda: _int("MAX_REQUEST_BYTES", 1_000_000))
    user_rate_limit_per_min: int = field(default_factory=lambda: _int("USER_RATE_LIMIT_PER_MIN", 180))
    auth_rate_limit_per_min: int = field(default_factory=lambda: _int("AUTH_RATE_LIMIT_PER_MIN", 20))
    max_revisions: int = field(default_factory=lambda: _int("MAX_REVISIONS", 3))
    max_followup_rounds: int = field(default_factory=lambda: _int("MAX_FOLLOWUP_ROUNDS", 2))
    llm_timeout_seconds: int = field(default_factory=lambda: _int("LLM_TIMEOUT_SECONDS", 120))
    # First AI call after server start (or after a long idle gap) gets a longer timeout,
    # because the free Render instance may still be waking up.
    llm_cold_start_timeout_seconds: int = field(default_factory=lambda: _int("LLM_COLD_START_TIMEOUT_SECONDS", 150))
    llm_cold_start_idle_seconds: int = field(default_factory=lambda: _int("LLM_COLD_START_IDLE_SECONDS", 600))
    research_timeout_seconds: int = field(default_factory=lambda: _int("RESEARCH_TIMEOUT_SECONDS", 25))
    max_research_queries: int = field(default_factory=lambda: _int("MAX_RESEARCH_QUERIES", 4))
    max_research_extractions: int = field(default_factory=lambda: _int("MAX_RESEARCH_EXTRACTIONS", 3))
    admin_emails: list[str] = field(
        default_factory=lambda: [e.strip().lower() for e in os.environ.get("ADMIN_EMAILS", "").split(",") if e.strip()]
    )

    @property
    def database_url(self) -> str:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        return f"sqlite:///{self.db_path}"


_settings: Settings | None = None


def get_settings() -> Settings:
    global _settings
    if _settings is None:
        _settings = Settings()
    return _settings


def reload_settings() -> Settings:
    global _settings
    _settings = Settings()
    return _settings


def env_flag(name: str) -> bool:
    return bool(os.environ.get(name, "").strip())
