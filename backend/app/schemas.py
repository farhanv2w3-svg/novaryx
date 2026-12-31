"""Pydantic schemas for agent inputs/outputs and API payloads."""
from __future__ import annotations

import json
from datetime import datetime
from typing import Literal, Optional, Union, get_args, get_origin

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="ignore")

    @model_validator(mode="before")
    @classmethod
    def _coerce_llm_shapes(cls, data):
        """Real models sometimes return a list or object where a text field is expected.
        Join it into text instead of rejecting the whole blueprint."""
        if not isinstance(data, dict):
            return data
        out = dict(data)
        for name, field in cls.model_fields.items():
            if name not in out:
                continue
            value = out[name]
            ann = field.annotation
            expects_str = ann is str or (get_origin(ann) is Union and str in get_args(ann))
            if expects_str:
                if isinstance(value, list):
                    out[name] = "; ".join(str(v) for v in value)
                elif isinstance(value, dict):
                    out[name] = json.dumps(value, ensure_ascii=False)
                elif value is None and ann is str:
                    out[name] = ""
                continue
            expects_str_list = get_origin(ann) is list and str in get_args(ann)
            if expects_str_list and isinstance(value, list):
                cleaned = []
                for item in value:
                    if isinstance(item, str):
                        cleaned.append(item)
                    elif isinstance(item, dict):
                        cleaned.append(", ".join(f"{k}: {v}" for k, v in item.items()))
                    elif item is not None:
                        cleaned.append(str(item))
                out[name] = cleaned
        return out


# ---------------------------------------------------------------- shared
DOMAINS = {
    "A": "Personal AI and productivity",
    "B": "Business and commercial",
    "C": "Management and organizational",
    "D": "Agentic AI systems",
    "E": "New software products and existing apps",
}

TASK_STATUSES = ["not_started", "in_progress", "blocked", "completed", "needs_review"]
TASK_STATUS_LABELS = {
    "not_started": "Not started",
    "in_progress": "In progress",
    "blocked": "Blocked",
    "completed": "Completed",
    "needs_review": "Needs review",
}
CLASSIFICATION_LABELS = {
    1: "Human-required",
    2: "AI-assisted",
    3: "Suitable for automation",
    4: "Human approval required",
}


class Question(StrictModel):
    id: str
    question: str
    why: str = ""


class ClarificationRequest(StrictModel):
    reason: str
    questions: list[Question] = Field(default_factory=list)


# ---------------------------------------------------------------- orchestrator
class Brief(StrictModel):
    title: str
    objective: str
    problem_statement: str = ""
    domain: list[str] = Field(default_factory=lambda: ["E"])
    target_users: list[str] = Field(default_factory=list)
    key_features: list[str] = Field(default_factory=list)
    constraints: list[str] = Field(default_factory=list)
    budget: str = "free-tier preferred"
    existing_system: Optional[str] = None
    success_criteria: list[str] = Field(default_factory=list)
    assumptions: list[str] = Field(default_factory=list)
    original_requirements: list[str] = Field(default_factory=list)

    @field_validator("domain")
    @classmethod
    def _domain_valid(cls, v: list[str]) -> list[str]:
        cleaned = [d for d in v if d in DOMAINS]
        return cleaned or ["E"]


class OrchestratorTurn(StrictModel):
    understanding: str = ""
    title: str = "Untitled project"
    domain: list[str] = Field(default_factory=lambda: ["E"])
    questions: list[Question] = Field(default_factory=list)
    ready_to_generate: bool = False
    brief: Optional[Brief] = None
    assumptions: list[str] = Field(default_factory=list)


# ---------------------------------------------------------------- research
class ResearchPlan(StrictModel):
    queries: list[str] = Field(default_factory=list)
    clarification_request: Optional[ClarificationRequest] = None


class Finding(StrictModel):
    finding_id: str
    description: str
    source_url: str
    source_title: str = ""
    date_accessed: str = ""
    excerpt: str = ""
    confidence: float = Field(ge=0.0, le=1.0, default=0.5)
    relevance: str = ""


class ResearchOutput(StrictModel):
    summary: str = ""
    findings: list[Finding] = Field(default_factory=list)
    gaps: list[str] = Field(default_factory=list)
    clarification_request: Optional[ClarificationRequest] = None


# ---------------------------------------------------------------- architecture
class TechChoice(StrictModel):
    category: str
    choice: str
    why: str
    alternatives: list[str] = Field(default_factory=list)
    why_not_alternatives: str = ""
    expected_cost: str = "unknown"
    free_tier: str = "unknown"
    limitations: str = ""
    compatibility: str = ""


class Component(StrictModel):
    name: str
    responsibility: str
    technology: str = ""
    interfaces: list[str] = Field(default_factory=list)


class MermaidDiagram(StrictModel):
    title: str
    code: str


class SystemArchitecture(StrictModel):
    overview: str
    components: list[Component] = Field(default_factory=list)
    data_flow: list[str] = Field(default_factory=list)
    auth_flow: str = ""
    integration_flow: str = ""
    error_handling: str = ""
    deployment: str = ""
    mermaid_diagrams: list[MermaidDiagram] = Field(default_factory=list)


class DBColumn(StrictModel):
    name: str
    type: str
    constraints: str = ""
    description: str = ""


class DBTable(StrictModel):
    name: str
    columns: list[DBColumn] = Field(default_factory=list)
    primary_key: str = "id"
    foreign_keys: list[str] = Field(default_factory=list)
    indexes: list[str] = Field(default_factory=list)
    constraints: list[str] = Field(default_factory=list)
    relationships: list[str] = Field(default_factory=list)


class DatabaseDesign(StrictModel):
    overview: str = ""
    tables: list[DBTable] = Field(default_factory=list)
    migration_plan: str = ""


class APIEndpoint(StrictModel):
    method: str
    path: str
    purpose: str
    auth: str = "required"
    request_schema: str = ""
    response_schema: str = ""
    validation_rules: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
    rate_limit: str = ""


class APISpec(StrictModel):
    overview: str = ""
    endpoints: list[APIEndpoint] = Field(default_factory=list)


class UserWorkflow(StrictModel):
    name: str
    type: Literal["normal", "failure", "permission", "exception"] = "normal"
    steps: list[str] = Field(default_factory=list)
    outcome: str = ""


class ThreatScenario(StrictModel):
    scenario: str
    likelihood: str = ""
    impact: str = ""
    mitigation: str = ""


class SecurityPlan(StrictModel):
    authentication: str = ""
    authorization: str = ""
    data_protection: str = ""
    input_validation: str = ""
    secrets_management: str = ""
    api_security: str = ""
    abuse_prevention: str = ""
    logging: str = ""
    privacy: str = ""
    threat_scenarios: list[ThreatScenario] = Field(default_factory=list)


class Phase(StrictModel):
    name: str
    goal: str = ""
    modules: list[str] = Field(default_factory=list)
    milestones: list[str] = Field(default_factory=list)
    dependencies: list[str] = Field(default_factory=list)
    acceptance_criteria: list[str] = Field(default_factory=list)
    effort: str = ""


class Roadmap(StrictModel):
    phases: list[Phase] = Field(default_factory=list)


class HumanAITask(StrictModel):
    task_id: str
    title: str
    classification: int = Field(ge=1, le=4)
    ai_can_do: str = ""
    human_verifies: str = ""
    why: str = ""


class HumanAIPlan(StrictModel):
    overview: str = ""
    tasks: list[HumanAITask] = Field(default_factory=list)


class Risk(StrictModel):
    category: str
    description: str
    severity: str = "medium"
    likelihood: str = "medium"
    mitigation: str = ""


class RiskAnalysis(StrictModel):
    risks: list[Risk] = Field(default_factory=list)


class ProjectDefinition(StrictModel):
    overview: str
    problem_statement: str
    target_users: list[str] = Field(default_factory=list)
    objectives: list[str] = Field(default_factory=list)
    functional_requirements: list[str] = Field(default_factory=list)
    non_functional_requirements: list[str] = Field(default_factory=list)
    in_scope: list[str] = Field(default_factory=list)
    out_of_scope: list[str] = Field(default_factory=list)
    assumptions: list[str] = Field(default_factory=list)


class TaskItem(StrictModel):
    task_id: str
    title: str
    description: str = ""
    phase: str = "Phase 1"
    priority: Literal["critical", "high", "medium", "low"] = "medium"
    estimated_effort: str = ""
    dependencies: list[str] = Field(default_factory=list)
    required_tools: list[str] = Field(default_factory=list)
    classification: int = Field(ge=1, le=4, default=2)
    acceptance_criteria: list[str] = Field(default_factory=list)


class AgenticDesign(StrictModel):
    orchestrator_architecture: str = ""
    agent_responsibilities: list[str] = Field(default_factory=list)
    communication_protocol: str = ""
    tool_permissions: list[str] = Field(default_factory=list)
    memory_architecture: str = ""
    context_management: str = ""
    human_approval: str = ""
    tool_failure_handling: str = ""
    retry_policy: str = ""
    loop_prevention: str = ""
    model_selection: str = ""
    token_cost_estimate: str = ""
    security_prompt_injection: str = ""


class Blueprint(StrictModel):
    revision_notes: str = ""
    summary: str = ""
    project_definition: ProjectDefinition
    stack_selection: list[TechChoice] = Field(default_factory=list)
    architecture: SystemArchitecture
    database: DatabaseDesign
    api: APISpec
    workflows: list[UserWorkflow] = Field(default_factory=list)
    security: SecurityPlan
    roadmap: Roadmap
    human_ai_plan: HumanAIPlan
    risk_analysis: RiskAnalysis
    task_sheet: list[TaskItem] = Field(default_factory=list)
    agentic_design: Optional[AgenticDesign] = None


# ---------------------------------------------------------------- critique
class CritiqueFinding(StrictModel):
    id: str
    severity: Literal["critical", "major", "minor"]
    category: str = "general"
    affected: str = ""
    explanation: str
    required_correction: str = ""
    suggested_improvement: str = ""


class RequirementCoverage(StrictModel):
    requirement: str
    covered: bool = True
    where: str = ""


class CritiqueReport(StrictModel):
    decision: Literal["PASS", "FAIL"]
    summary: str = ""
    findings: list[CritiqueFinding] = Field(default_factory=list)
    requirements_coverage: list[RequirementCoverage] = Field(default_factory=list)


# ---------------------------------------------------------------- API payloads
class RegisterRequest(BaseModel):
    email: str = Field(min_length=3, max_length=255)
    password: str = Field(min_length=8, max_length=128)
    name: str = Field(default="", max_length=120)


class LoginRequest(BaseModel):
    email: str
    password: str


class GuestClaimRequest(BaseModel):
    guest_token: str = Field(min_length=10, max_length=4000)


class CredentialSaveRequest(BaseModel):
    api_key: Optional[str] = Field(default=None, max_length=4000)
    account_id: Optional[str] = Field(default=None, max_length=200)
    model: Optional[str] = Field(default=None, max_length=160)


class CredentialTestRequest(BaseModel):
    api_key: Optional[str] = Field(default=None, max_length=4000)
    account_id: Optional[str] = Field(default=None, max_length=200)
    model: Optional[str] = Field(default=None, max_length=160)


class ProjectCreateRequest(BaseModel):
    prompt: str = Field(min_length=5, max_length=20000)
    title: str = Field(default="", max_length=200)
    project_type: Literal["idea", "problem", "existing_system", "feature_request", "workflow", "agent_idea"] = "idea"
    existing_url: Optional[str] = Field(default=None, max_length=2000)


class AnswerItem(BaseModel):
    question_id: str = Field(max_length=64)
    answer: str = Field(min_length=1, max_length=4000)


class ProjectAnswersRequest(BaseModel):
    answers: list[AnswerItem] = Field(min_length=1, max_length=10)


class TaskUpdateRequest(BaseModel):
    status: Optional[Literal["not_started", "in_progress", "blocked", "completed", "needs_review"]] = None
    notes: Optional[str] = Field(default=None, max_length=5000)
    blocker: Optional[str] = Field(default=None, max_length=2000)


class ProviderUpdateRequest(BaseModel):
    display_name: Optional[str] = Field(default=None, max_length=120)
    model: Optional[str] = Field(default=None, max_length=160)
    model_groups: Optional[list[Literal["orchestrator", "research", "architect", "critique"]]] = None
    priority: Optional[int] = Field(default=None, ge=0, le=1000)
    group_priority: Optional[dict[str, int]] = None
    enabled: Optional[bool] = None
    paid: Optional[bool] = None
    rpm: Optional[int] = Field(default=None, ge=0)
    rpd: Optional[int] = Field(default=None, ge=0)
    tpm: Optional[int] = Field(default=None, ge=0)
    tpd: Optional[int] = Field(default=None, ge=0)
    concurrency_limit: Optional[int] = Field(default=None, ge=0)
    input_cost_per_million: Optional[float] = Field(default=None, ge=0)
    output_cost_per_million: Optional[float] = Field(default=None, ge=0)
    monthly_credit_limit: Optional[float] = Field(default=None, ge=0)
    unknown_fields: list[str] = Field(default_factory=list)  # fields to reset to "unknown" (null)


class SettingsUpdateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)


class PasswordChangeRequest(BaseModel):
    current_password: str
    new_password: str = Field(min_length=8, max_length=128)


class ProjectOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    title: str
    initial_prompt: str
    domain: list[str]
    project_type: str
    stage: str
    validation_status: str
    generation_error: Optional[str] = None
    created_at: datetime
    updated_at: datetime
