"""SQLAlchemy ORM models for NOVARYX (section 12 entities)."""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import (
    JSON,
    Boolean,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import relationship

from .db import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class User(Base):
    __tablename__ = "users"
    id = Column(Integer, primary_key=True)
    email = Column(String(255), unique=True, nullable=False, index=True)
    name = Column(String(120), nullable=False, default="")
    password_hash = Column(String(255), nullable=False)
    role = Column(String(20), nullable=False, default="user")  # user | admin
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)

    projects = relationship("Project", back_populates="owner", cascade="all, delete-orphan")


class Project(Base):
    __tablename__ = "projects"
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    title = Column(String(200), nullable=False, default="Untitled project")
    initial_prompt = Column(Text, nullable=False)
    domain = Column(JSON, nullable=False, default=list)  # list of domain letters
    project_type = Column(String(40), nullable=False, default="idea")
    stage = Column(String(30), nullable=False, default="clarifying")
    # clarifying | ready | generating | completed | failed
    brief_json = Column(JSON, nullable=True)
    followup_rounds = Column(Integer, nullable=False, default=0)
    validation_status = Column(String(30), nullable=False, default="pending")
    # pending | passed | unresolved
    generation_error = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)

    owner = relationship("User", back_populates="projects")
    requirements = relationship("ProjectRequirement", cascade="all, delete-orphan", order_by="ProjectRequirement.id")
    messages = relationship("ConversationMessage", cascade="all, delete-orphan", order_by="ConversationMessage.id")
    clarifications = relationship("ClarificationResponse", cascade="all, delete-orphan", order_by="ClarificationResponse.id")


class ProjectRequirement(Base):
    __tablename__ = "project_requirements"
    id = Column(Integer, primary_key=True)
    project_id = Column(Integer, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    kind = Column(String(40), nullable=False)  # idea | problem | existing_url | feature_request | workflow | agent_idea | constraint
    content = Column(Text, nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)


class ConversationMessage(Base):
    __tablename__ = "conversation_messages"
    id = Column(Integer, primary_key=True)
    project_id = Column(Integer, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    role = Column(String(20), nullable=False)  # user | assistant | system
    kind = Column(String(20), nullable=False, default="message")  # message | question | answer | brief | notice
    content = Column(Text, nullable=False)
    data_json = Column(JSON, nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)


class ClarificationResponse(Base):
    __tablename__ = "clarification_responses"
    id = Column(Integer, primary_key=True)
    project_id = Column(Integer, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    round = Column(Integer, nullable=False, default=1)
    question_id = Column(String(64), nullable=False)
    question = Column(Text, nullable=False)
    answer = Column(Text, nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)


class ResearchFinding(Base):
    __tablename__ = "research_findings"
    id = Column(Integer, primary_key=True)
    project_id = Column(Integer, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    run_id = Column(String(64), nullable=False, index=True)
    finding_id = Column(String(20), nullable=False)
    description = Column(Text, nullable=False)
    source_url = Column(Text, nullable=False)
    source_title = Column(Text, nullable=False)
    date_accessed = Column(String(40), nullable=False)
    excerpt = Column(Text, nullable=False)
    confidence = Column(Float, nullable=False)
    relevance = Column(Text, nullable=False)
    mock = Column(Boolean, nullable=False, default=False)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)


class ResearchSource(Base):
    __tablename__ = "research_sources"
    id = Column(Integer, primary_key=True)
    project_id = Column(Integer, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    run_id = Column(String(64), nullable=False, index=True)
    url = Column(Text, nullable=False)
    normalized_url = Column(Text, nullable=False)
    title = Column(Text, nullable=False)
    source_type = Column(String(20), nullable=False, default="unknown")  # official | secondary | unknown
    date_accessed = Column(String(40), nullable=False)
    provider = Column(String(30), nullable=False)
    snippet = Column(Text, nullable=False, default="")
    mock = Column(Boolean, nullable=False, default=False)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
    __table_args__ = (UniqueConstraint("project_id", "run_id", "normalized_url", name="uq_source_run_url"),)


class AgentExecution(Base):
    __tablename__ = "agent_executions"
    id = Column(Integer, primary_key=True)
    project_id = Column(Integer, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    run_id = Column(String(64), nullable=False, index=True)
    agent = Column(String(30), nullable=False)  # orchestrator | research | architect | critique
    attempt = Column(Integer, nullable=False, default=1)
    status = Column(String(20), nullable=False, default="running")  # running | completed | failed
    provider = Column(String(40), nullable=True)
    model = Column(String(120), nullable=True)
    started_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
    finished_at = Column(DateTime(timezone=True), nullable=True)
    duration_ms = Column(Integer, nullable=True)
    error = Column(Text, nullable=True)
    prompt_tokens = Column(Integer, nullable=True)
    completion_tokens = Column(Integer, nullable=True)


class AgentOutput(Base):
    __tablename__ = "agent_outputs"
    id = Column(Integer, primary_key=True)
    project_id = Column(Integer, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    execution_id = Column(Integer, ForeignKey("agent_executions.id", ondelete="CASCADE"), nullable=False, index=True)
    agent = Column(String(30), nullable=False)
    output_json = Column(JSON, nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)


class BlueprintVersion(Base):
    __tablename__ = "blueprint_versions"
    id = Column(Integer, primary_key=True)
    project_id = Column(Integer, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    run_id = Column(String(64), nullable=False, index=True)
    version = Column(Integer, nullable=False)
    content_json = Column(JSON, nullable=False)
    is_final = Column(Boolean, nullable=False, default=False)
    validation_status = Column(String(30), nullable=False, default="pending")  # passed | unresolved
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
    __table_args__ = (UniqueConstraint("project_id", "version", name="uq_blueprint_version"),)


class CritiqueReport(Base):
    __tablename__ = "critique_reports"
    id = Column(Integer, primary_key=True)
    project_id = Column(Integer, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    run_id = Column(String(64), nullable=False, index=True)
    blueprint_version = Column(Integer, nullable=False)
    decision = Column(String(10), nullable=False)  # PASS | FAIL
    summary = Column(Text, nullable=False, default="")
    findings_json = Column(JSON, nullable=False, default=list)
    requirements_coverage = Column(JSON, nullable=False, default=list)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)


class RevisionHistory(Base):
    __tablename__ = "revision_history"
    id = Column(Integer, primary_key=True)
    project_id = Column(Integer, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    run_id = Column(String(64), nullable=False, index=True)
    from_version = Column(Integer, nullable=False)
    to_version = Column(Integer, nullable=False)
    critique_report_id = Column(Integer, ForeignKey("critique_reports.id", ondelete="SET NULL"), nullable=True)
    changes_summary = Column(Text, nullable=False, default="")
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)


class DevelopmentTask(Base):
    __tablename__ = "development_tasks"
    id = Column(Integer, primary_key=True)
    project_id = Column(Integer, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    task_id = Column(String(30), nullable=False)
    title = Column(String(300), nullable=False)
    description = Column(Text, nullable=False, default="")
    phase = Column(String(120), nullable=False, default="Phase 1")
    priority = Column(String(20), nullable=False, default="medium")
    estimated_effort = Column(String(60), nullable=False, default="")
    required_tools = Column(JSON, nullable=False, default=list)
    classification = Column(Integer, nullable=False, default=2)
    acceptance_criteria = Column(JSON, nullable=False, default=list)
    status = Column(String(20), nullable=False, default="not_started")
    # not_started | in_progress | blocked | completed | needs_review
    notes = Column(Text, nullable=False, default="")
    blocker = Column(Text, nullable=False, default="")
    sort_order = Column(Integer, nullable=False, default=0)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)
    __table_args__ = (
        UniqueConstraint("project_id", "task_id", name="uq_project_task"),
        Index("ix_task_project_status", "project_id", "status"),
    )


class TaskDependency(Base):
    __tablename__ = "task_dependencies"
    id = Column(Integer, primary_key=True)
    task_pk = Column(Integer, ForeignKey("development_tasks.id", ondelete="CASCADE"), nullable=False, index=True)
    depends_on_pk = Column(Integer, ForeignKey("development_tasks.id", ondelete="CASCADE"), nullable=False)
    __table_args__ = (UniqueConstraint("task_pk", "depends_on_pk", name="uq_task_dependency"),)


class TaskStatusHistory(Base):
    __tablename__ = "task_status_history"
    id = Column(Integer, primary_key=True)
    task_pk = Column(Integer, ForeignKey("development_tasks.id", ondelete="CASCADE"), nullable=False, index=True)
    from_status = Column(String(20), nullable=True)
    to_status = Column(String(20), nullable=False)
    note = Column(Text, nullable=False, default="")
    changed_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)


class ProviderConfiguration(Base):
    __tablename__ = "provider_configurations"
    id = Column(Integer, primary_key=True)
    provider = Column(String(40), nullable=False)  # gemini | groq | openrouter | cloudflare | cohere | nvidia_nim | mock
    model = Column(String(160), nullable=False)
    display_name = Column(String(120), nullable=False, default="")
    model_groups = Column(JSON, nullable=False, default=list)  # orchestrator, research, architect, critique
    priority = Column(Integer, nullable=False, default=50)  # lower = tried first (default order)
    group_priority = Column(JSON, nullable=False, default=dict)  # per-group order overrides, e.g. {"architect": 10}
    enabled = Column(Boolean, nullable=False, default=True)
    paid = Column(Boolean, nullable=False, default=False)  # True if model is paid-only; blocked in free-only mode
    input_cost_per_million = Column(Float, nullable=True)  # None = unknown
    output_cost_per_million = Column(Float, nullable=True)
    rpm = Column(Integer, nullable=True)  # None = unknown
    rpd = Column(Integer, nullable=True)
    tpm = Column(Integer, nullable=True)
    tpd = Column(Integer, nullable=True)
    concurrency_limit = Column(Integer, nullable=True)
    monthly_credit_limit = Column(Float, nullable=True)
    health_status = Column(String(20), nullable=False, default="ok")  # ok | cooldown | degraded | invalid_key | disabled
    cooldown_until = Column(DateTime(timezone=True), nullable=True)
    last_error = Column(Text, nullable=True)
    last_error_at = Column(DateTime(timezone=True), nullable=True)
    last_success_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)
    __table_args__ = (UniqueConstraint("provider", "model", name="uq_provider_model"),)


class APIUsageRecord(Base):
    __tablename__ = "api_usage_records"
    id = Column(Integer, primary_key=True)
    request_id = Column(String(64), nullable=False, index=True)
    provider_config_id = Column(Integer, ForeignKey("provider_configurations.id", ondelete="SET NULL"), nullable=True, index=True)
    provider = Column(String(40), nullable=False)
    model = Column(String(160), nullable=False)
    model_group = Column(String(40), nullable=False)
    project_id = Column(Integer, nullable=True)
    agent = Column(String(30), nullable=False)
    status = Column(String(24), nullable=False, default="reserved")
    # reserved | success | failed | rate_limited | rejected | invalid_key | malformed
    reserved_tokens = Column(Integer, nullable=False, default=0)
    estimated_input_tokens = Column(Integer, nullable=False, default=0)
    actual_input_tokens = Column(Integer, nullable=False, default=0)
    actual_output_tokens = Column(Integer, nullable=False, default=0)
    latency_ms = Column(Integer, nullable=True)
    error_type = Column(String(40), nullable=True)
    http_status = Column(Integer, nullable=True)
    provider_reported_remaining = Column(JSON, nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
    completed_at = Column(DateTime(timezone=True), nullable=True)
    __table_args__ = (Index("ix_usage_cfg_created", "provider_config_id", "created_at"),)


class ExecutionEvent(Base):
    __tablename__ = "execution_events"
    id = Column(Integer, primary_key=True)
    project_id = Column(Integer, ForeignKey("projects.id", ondelete="CASCADE"), nullable=True, index=True)
    run_id = Column(String(64), nullable=True, index=True)
    event_type = Column(String(50), nullable=False)
    stage = Column(String(40), nullable=False, default="")
    message = Column(Text, nullable=False, default="")
    data_json = Column(JSON, nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)


class UserCredential(Base):
    """Per-user provider credential. The API key is stored only as an encrypted token."""
    __tablename__ = "user_credentials"
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    provider = Column(String(40), nullable=False)
    encrypted_key = Column(Text, nullable=False)
    key_mask = Column(String(32), nullable=False, default="")
    account_id = Column(String(200), nullable=True)
    model = Column(String(160), nullable=True)
    status = Column(String(20), nullable=False, default="connected")  # connected | failed
    last_error = Column(Text, nullable=True)
    last_tested_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)
    __table_args__ = (UniqueConstraint("user_id", "provider", name="uq_user_credential_provider"),)


class ProviderUsageEvent(Base):
    """One real provider request made for a signed-in user (personal or platform key)."""
    __tablename__ = "provider_usage_events"
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    provider = Column(String(40), nullable=False)
    model = Column(String(160), nullable=False, default="")
    key_source = Column(String(20), nullable=False, default="platform")  # personal | platform
    status = Column(String(20), nullable=False, default="success")  # success | failed
    input_tokens = Column(Integer, nullable=False, default=0)
    output_tokens = Column(Integer, nullable=False, default=0)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
