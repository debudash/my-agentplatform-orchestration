"""API response models (the OpenAPI contract the UI client is generated from)."""

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from yuno.domain.models import (
    AgentSpec,
    Decision,
    FieldType,
    Op,
    OutputContract,
    ProposedActionKind,
    ProposedActionStatus,
    TelegramStatus,
    WorkflowSpec,
)


class AgentOut(BaseModel):
    id: uuid.UUID
    name: str
    version: int
    version_id: uuid.UUID
    spec: AgentSpec
    updated_at: datetime


class AgentVersionOut(BaseModel):
    id: uuid.UUID
    version: int
    created_by: str
    created_at: datetime
    spec: dict[str, Any] = Field(description="As stored; an AgentSpec when `valid`")
    valid: bool = Field(description="The stored spec still validates as today's AgentSpec")


class WorkflowOut(BaseModel):
    id: uuid.UUID
    name: str
    version: int
    version_id: uuid.UUID
    template: str | None
    spec: WorkflowSpec
    updated_at: datetime


class WorkflowVersionOut(BaseModel):
    id: uuid.UUID
    version: int
    created_by: str
    created_at: datetime
    spec: WorkflowSpec


class ContractsOut(BaseModel):
    contracts: list[OutputContract]
    operators_by_type: dict[FieldType, list[Op]]


class ModelInfo(BaseModel):
    name: str
    input_usd_per_mtok: float
    output_usd_per_mtok: float


class ModelsOut(BaseModel):
    price_table_version: str
    models: list[ModelInfo]


class ValidationProblem(BaseModel):
    element: str
    message: str


class StepOut(BaseModel):
    id: uuid.UUID
    seq: int
    node_id: str
    agent: str
    agent_version: int | None = None  # story 37: the AgentVersion number this Step ran
    status: str
    status_reason: str | None
    tool_calls: int
    handoff_attempts: int
    tokens_in: int
    tokens_out: int
    cost_usd: float
    started_at: datetime | None
    ended_at: datetime | None


class ToolCallOut(BaseModel):
    id: uuid.UUID
    step_id: uuid.UUID
    tool: str
    args: dict[str, Any]
    result: dict[str, Any]
    ok: bool
    error_code: str | None
    evidence_id: str | None
    injection_suspected: bool
    attempts: int
    duration_ms: int
    created_at: datetime


class HandoffOut(BaseModel):
    id: uuid.UUID
    step_id: uuid.UUID
    node_id: str
    agent: str
    contract: str
    payload: dict[str, Any]
    created_at: datetime


class EventOut(BaseModel):
    id: int
    run_id: uuid.UUID | None
    step_id: uuid.UUID | None
    type: str
    data: dict[str, Any]
    created_at: datetime


class RunSummary(BaseModel):
    id: uuid.UUID
    workflow: str
    status: str
    status_reason: str | None
    triggered_by: str
    trigger_kind: str
    step_count: int
    tokens_in: int
    tokens_out: int
    cost_usd: float
    trace_id: str | None
    created_at: datetime
    ended_at: datetime | None
    agent_versions: dict[str, Any] = Field(default_factory=dict, description="Agent name -> pinned AgentVersion id")


class ProposedActionSummary(BaseModel):
    id: uuid.UUID
    tool: str
    kind: ProposedActionKind
    args: dict[str, Any]
    status: ProposedActionStatus
    evidence_ids: list[str]
    expires_at: datetime
    result: dict[str, Any] | None


class RunDetail(RunSummary):
    input: dict[str, Any]
    state: dict[str, Any]
    spec: WorkflowSpec
    limits: dict[str, Any]
    skill_versions: dict[str, Any]
    workflow_version: int | None = None  # story 37: the WorkflowVersion number the Run pinned
    steps: list[StepOut]
    handoffs: list[HandoffOut]
    tool_calls: list[ToolCallOut]
    proposed_actions: list[ProposedActionSummary]


class RunCreated(BaseModel):
    id: uuid.UUID
    status: str


class ScheduleOut(BaseModel):
    id: uuid.UUID
    name: str
    kind: str
    expr: str
    timezone: str
    target_kind: str
    target_id: uuid.UUID
    target_name: str | None
    input: dict[str, Any]
    catch_up: str
    enabled: bool
    system: bool
    created_by: str
    description: str
    next_fire_at: datetime | None
    last_fired_at: datetime | None
    created_at: datetime


class ApprovalOut(BaseModel):
    id: uuid.UUID
    proposed_action_id: uuid.UUID
    decision: Decision
    decided_by: str
    reason: str
    args_hash: str
    created_at: datetime


class EvidenceLink(BaseModel):
    evidence_id: str
    tool: str | None = None
    tool_call_id: uuid.UUID | None = None


class ProposedActionOut(BaseModel):
    id: uuid.UUID
    run_id: uuid.UUID
    step_id: uuid.UUID
    tool: str
    kind: ProposedActionKind
    args: dict[str, Any]
    args_hash: str
    idempotency_key: str
    evidence_ids: list[str]
    evidence: list[EvidenceLink]
    status: ProposedActionStatus
    result: dict[str, Any] | None
    execution_attempts: int
    expires_at: datetime
    created_at: datetime
    executed_at: datetime | None
    agent: str | None
    node_id: str | None
    workflow: str
    run_status: str
    run_triggered_by: str
    approval: ApprovalOut | None


class SkillVersionOut(BaseModel):
    id: uuid.UUID
    version: int
    description: str
    body: str
    tools_mentioned: list[str]
    created_at: datetime


class SkillOut(BaseModel):
    id: uuid.UUID
    name: str
    version: int
    description: str
    body: str
    tools_mentioned: list[str]
    attached_to: list[str]
    updated_at: datetime


class SkillCheck(BaseModel):
    tools_mentioned: list[str]
    problems: list[ValidationProblem]


class EvalRunSummaryOut(BaseModel):
    """One stored eval run (model results only: scripted smoke runs are never stored)."""

    id: uuid.UUID
    label: str
    split: str
    mode: str
    dataset_version: str | None
    prompts: str | None
    model_override: str | None
    models: list[str]
    cases: int
    deterministic_pass_rate: float
    e2e_success: float
    test_deterministic_pass_rate: float | None
    test_e2e_success: float | None
    cost_per_completed_task_usd: float | None
    total_cost_usd: float
    rubric_mean: float | None
    judge_agreement_exact: float | None
    judge_agreement_within_one: float | None
    cassette_misses: int
    created_at: datetime


class EvalScoreOut(BaseModel):
    name: str
    passed: bool
    score: float
    details: str


class EvalCaseResultOut(BaseModel):
    id: str
    split: str
    category: str
    status: str
    run_id: uuid.UUID | None
    cost_usd: float
    tokens: int
    wall_seconds: float | None
    evaluators: list[EvalScoreOut]
    judge_scores: dict[str, int]
    judge_error: str | None


class EvalRunOut(EvalRunSummaryOut):
    evaluators: dict[str, float]
    results: list[EvalCaseResultOut]


# ---------------------------------------------------------------- ops (S12)

class ReadyOut(BaseModel):
    status: str
    model_mode: str
    checks: dict[str, str]


class Termination(BaseModel):
    run_id: uuid.UUID
    workflow: str
    status: str
    reason: str | None
    ended_at: datetime | None


class NextFire(BaseModel):
    schedule_id: uuid.UUID
    name: str
    next_fire_at: datetime


class OpsSummary(BaseModel):
    """What an operator watches: work waiting, decisions waiting, money spent, and how models are answered."""

    queue_depth: int = Field(description="Queued Steps of Runs that can still run")
    runs_queued: int
    runs_running: int
    runs_awaiting_approval: int
    pending_approvals: int
    pending_memories: int
    spend_today_usd: float = Field(description="Live model spend since 00:00 UTC, the amount the daily budget caps")
    metered_today_usd: float = Field(description="Cost of every model call today, replayed and scripted costed as live")
    daily_budget_usd: float
    model_mode: str = Field(description="The gateway's mode (live, replay, scripted), or 'unreachable'")
    recent_terminations: list[Termination] = Field(description="The last Runs stopped by a limit, the watchdog or a failure")
    next_schedules: list[NextFire]
    telegram: TelegramStatus
    jaeger_url: str | None = Field(description="Jaeger UI base URL when tracing export is configured")
    generated_at: datetime
