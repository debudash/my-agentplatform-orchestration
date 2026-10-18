"""Platform database schema (database `platform`). Migrations live in src/yuno/db/migrations."""

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    false,
    func,
)
from sqlalchemy import (
    text as sql_text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    type_annotation_map = {dict[str, Any]: JSONB, list[Any]: JSONB}


def _id() -> Mapped[uuid.UUID]:
    return mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)


def _ts(nullable: bool = False) -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), nullable=nullable,
                         server_default=None if nullable else func.now())


# ---------------------------------------------------------------- configuration

class Agent(Base):
    __tablename__ = "agents"
    id: Mapped[uuid.UUID] = _id()
    name: Mapped[str] = mapped_column(String(80), unique=True)
    current_version: Mapped[int] = mapped_column(Integer, default=1)
    deleted: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = _ts()
    updated_at: Mapped[datetime] = _ts()


class AgentVersion(Base):
    __tablename__ = "agent_versions"
    id: Mapped[uuid.UUID] = _id()
    agent_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("agents.id"))
    version: Mapped[int] = mapped_column(Integer)
    spec: Mapped[dict[str, Any]]
    created_by: Mapped[str] = mapped_column(String(80), default="system")
    created_at: Mapped[datetime] = _ts()
    __table_args__ = (UniqueConstraint("agent_id", "version"),)


class Skill(Base):
    __tablename__ = "skills"
    id: Mapped[uuid.UUID] = _id()
    name: Mapped[str] = mapped_column(String(64), unique=True)
    current_version: Mapped[int] = mapped_column(Integer, default=1)
    deleted: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())  # ISS-066: versions stay
    created_at: Mapped[datetime] = _ts()


class SkillVersion(Base):
    __tablename__ = "skill_versions"
    id: Mapped[uuid.UUID] = _id()
    skill_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("skills.id"))
    version: Mapped[int] = mapped_column(Integer)
    description: Mapped[str] = mapped_column(Text)
    body: Mapped[str] = mapped_column(Text)
    tools_mentioned: Mapped[list[Any]] = mapped_column(JSONB, default=list)
    created_at: Mapped[datetime] = _ts()
    __table_args__ = (UniqueConstraint("skill_id", "version"),)


class Workflow(Base):
    __tablename__ = "workflows"
    id: Mapped[uuid.UUID] = _id()
    name: Mapped[str] = mapped_column(String(80), unique=True)
    current_version: Mapped[int] = mapped_column(Integer, default=1)
    template: Mapped[str | None] = mapped_column(String(80), nullable=True)
    deleted: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = _ts()
    updated_at: Mapped[datetime] = _ts()


class WorkflowVersion(Base):
    __tablename__ = "workflow_versions"
    id: Mapped[uuid.UUID] = _id()
    workflow_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("workflows.id"))
    version: Mapped[int] = mapped_column(Integer)
    spec: Mapped[dict[str, Any]]
    created_by: Mapped[str] = mapped_column(String(80), default="system")
    created_at: Mapped[datetime] = _ts()
    __table_args__ = (UniqueConstraint("workflow_id", "version"),)


# ---------------------------------------------------------------- execution

class Run(Base):
    __tablename__ = "runs"
    id: Mapped[uuid.UUID] = _id()
    workflow_version_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("workflow_versions.id"))
    agent_version_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("agent_versions.id"))
    status: Mapped[str] = mapped_column(String(32), default="queued", index=True)
    status_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    state: Mapped[dict[str, Any]]
    spec: Mapped[dict[str, Any]]  # the WorkflowSpec this Run executes (snapshot)
    agent_versions: Mapped[dict[str, Any]]  # Agent name -> pinned AgentVersion id
    limits: Mapped[dict[str, Any]]
    trigger: Mapped[dict[str, Any]]
    triggered_by: Mapped[str] = mapped_column(String(120), default="system")
    trace_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    schedule_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("schedules.id"), nullable=True)
    fire_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    skill_versions: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    step_count: Mapped[int] = mapped_column(Integer, default=0)
    tokens_in: Mapped[int] = mapped_column(BigInteger, default=0)
    tokens_out: Mapped[int] = mapped_column(BigInteger, default=0)
    cost_usd: Mapped[Decimal] = mapped_column(Numeric(12, 6), default=0)
    cancel_requested: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = _ts()
    started_at: Mapped[datetime | None] = _ts(nullable=True)
    ended_at: Mapped[datetime | None] = _ts(nullable=True)
    __table_args__ = (UniqueConstraint("schedule_id", "fire_time", name="uq_run_schedule_fire"),
                      Index("ix_runs_created_at", "created_at"))  # S12: GET /runs, newest first


class Step(Base):
    __tablename__ = "steps"
    id: Mapped[uuid.UUID] = _id()
    run_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("runs.id"), index=True)
    seq: Mapped[int] = mapped_column(Integer)
    node_id: Mapped[str] = mapped_column(String(40))
    agent_version_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("agent_versions.id"))
    status: Mapped[str] = mapped_column(String(16), default="queued", index=True)
    status_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    session_id: Mapped[str | None] = mapped_column(String(80), nullable=True, index=True)
    runtime: Mapped[str] = mapped_column(String(16), default="standard")
    handoff_attempts: Mapped[int] = mapped_column(Integer, default=0)
    tool_calls: Mapped[int] = mapped_column(Integer, default=0)
    lease_until: Mapped[datetime | None] = _ts(nullable=True)
    tokens_in: Mapped[int] = mapped_column(BigInteger, default=0)
    tokens_out: Mapped[int] = mapped_column(BigInteger, default=0)
    cost_usd: Mapped[Decimal] = mapped_column(Numeric(12, 6), default=0)
    created_at: Mapped[datetime] = _ts()
    started_at: Mapped[datetime | None] = _ts(nullable=True)
    ended_at: Mapped[datetime | None] = _ts(nullable=True)
    __table_args__ = (UniqueConstraint("run_id", "seq"),)


class RuntimeSlot(Base):
    """A warm agent-runtime workspace for one static config, leased to one Step at a time (ISS-070)."""

    __tablename__ = "runtime_slots"
    token: Mapped[str] = mapped_column(String(64), primary_key=True)  # sent by the runtime as X-Yuno-Step
    config_hash: Mapped[str] = mapped_column(String(64))
    slot: Mapped[int] = mapped_column(Integer)
    base_url: Mapped[str] = mapped_column(String(200))
    directory: Mapped[str] = mapped_column(Text)
    step_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True, index=True)
    session_id: Mapped[str | None] = mapped_column(String(80), nullable=True)  # ISS-083
    leased_until: Mapped[datetime | None] = _ts(nullable=True)
    last_used_at: Mapped[datetime] = _ts()
    created_at: Mapped[datetime] = _ts()
    __table_args__ = (UniqueConstraint("config_hash", "slot"),)


class ToolCall(Base):
    __tablename__ = "tool_calls"
    id: Mapped[uuid.UUID] = _id()
    run_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("runs.id"), index=True)
    step_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("steps.id"), index=True)
    tool: Mapped[str] = mapped_column(String(64))
    args: Mapped[dict[str, Any]]
    result: Mapped[dict[str, Any]]
    ok: Mapped[bool] = mapped_column(Boolean)
    error_code: Mapped[str | None] = mapped_column(String(32), nullable=True)
    evidence_id: Mapped[str | None] = mapped_column(String(40), nullable=True, index=True)
    injection_suspected: Mapped[bool] = mapped_column(Boolean, default=False)
    attempts: Mapped[int] = mapped_column(Integer, default=1)
    duration_ms: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = _ts()


class Artifact(Base):
    """A file a sandboxed Agent staged (S11). Model-written: stored and released as data, never executed."""

    __tablename__ = "artifacts"
    id: Mapped[uuid.UUID] = _id()
    run_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("runs.id"), index=True)
    step_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("steps.id"))
    name: Mapped[str] = mapped_column(String(100))
    content: Mapped[str] = mapped_column(Text)
    sha256: Mapped[str] = mapped_column(String(64))
    size: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(16), default="staged")
    released_by_action: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    released_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    released_at: Mapped[datetime | None] = _ts(nullable=True)
    created_at: Mapped[datetime] = _ts()
    __table_args__ = (UniqueConstraint("step_id", "name", "sha256"),)


class Handoff(Base):
    __tablename__ = "handoffs"
    id: Mapped[uuid.UUID] = _id()
    run_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("runs.id"), index=True)
    step_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("steps.id"), unique=True)
    node_id: Mapped[str] = mapped_column(String(40))
    agent: Mapped[str] = mapped_column(String(80))
    contract: Mapped[str] = mapped_column(String(80))
    payload: Mapped[dict[str, Any]]
    created_at: Mapped[datetime] = _ts()


class Event(Base):
    """The Event Log: the platform's own timestamped record of a Run, streamed to the UI."""

    __tablename__ = "events"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    run_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("runs.id"), index=True, nullable=True)
    step_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    type: Mapped[str] = mapped_column(String(48))
    data: Mapped[dict[str, Any]]
    created_at: Mapped[datetime] = _ts()
    __table_args__ = (Index("ix_events_run_id_id", "run_id", "id"),)  # S12: a Run's events after a cursor


class ModelCall(Base):
    __tablename__ = "model_calls"
    id: Mapped[uuid.UUID] = _id()
    run_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True, index=True)
    step_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True, index=True)
    purpose: Mapped[str] = mapped_column(String(24), default="agent")
    mode: Mapped[str] = mapped_column(String(12))
    model: Mapped[str] = mapped_column(String(64))
    requested_model: Mapped[str] = mapped_column(String(64))
    cassette_key: Mapped[str | None] = mapped_column(String(64), nullable=True)
    stop_reason: Mapped[str | None] = mapped_column(String(32), nullable=True)
    tokens_in: Mapped[int] = mapped_column(Integer, default=0)
    tokens_out: Mapped[int] = mapped_column(Integer, default=0)
    cache_read: Mapped[int] = mapped_column(Integer, default=0)
    cache_write: Mapped[int] = mapped_column(Integer, default=0)
    cost_usd: Mapped[Decimal] = mapped_column(Numeric(12, 6), default=0)
    latency_ms: Mapped[int] = mapped_column(Integer, default=0)
    retries: Mapped[int] = mapped_column(Integer, default=0)
    fell_back: Mapped[bool] = mapped_column(Boolean, default=False)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = _ts()
    __table_args__ = (Index("ix_model_calls_created_at", "created_at"),)  # S12: today's spend


class GatewayScript(Base):
    """Scripted model behaviour for tests, keyed by agent name or step id."""

    __tablename__ = "gateway_scripts"
    key: Mapped[str] = mapped_column(String(120), primary_key=True)
    turns: Mapped[list[Any]] = mapped_column(JSONB)
    created_at: Mapped[datetime] = _ts()


# ---------------------------------------------------------------- approvals

class ProposedAction(Base):
    __tablename__ = "proposed_actions"
    id: Mapped[uuid.UUID] = _id()
    run_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("runs.id"), index=True)
    step_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("steps.id"))
    tool: Mapped[str] = mapped_column(String(64))
    kind: Mapped[str] = mapped_column(String(16), default="side_effect", server_default="side_effect")
    args: Mapped[dict[str, Any]]
    args_hash: Mapped[str] = mapped_column(String(64))
    idempotency_key: Mapped[str] = mapped_column(String(64), unique=True)
    evidence_ids: Mapped[list[Any]] = mapped_column(JSONB, default=list)
    status: Mapped[str] = mapped_column(String(16), default="pending", index=True)
    result: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    execution_attempts: Mapped[int] = mapped_column(Integer, default=0)
    lease_until: Mapped[datetime | None] = _ts(nullable=True)  # an executor's claim; a lapsed one is re-claimed
    claim_token: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)  # ISS-032
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = _ts()
    executed_at: Mapped[datetime | None] = _ts(nullable=True)


class Approval(Base):
    __tablename__ = "approvals"
    id: Mapped[uuid.UUID] = _id()
    proposed_action_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("proposed_actions.id"), unique=True)
    decision: Mapped[str] = mapped_column(String(8))
    decided_by: Mapped[str] = mapped_column(String(80))
    reason: Mapped[str] = mapped_column(Text, default="")
    args_hash: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = _ts()


# ---------------------------------------------------------------- memory

class Memory(Base):
    __tablename__ = "memories"
    id: Mapped[uuid.UUID] = _id()
    scope: Mapped[str] = mapped_column(String(16))
    agent_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("agents.id"), nullable=True, index=True)
    run_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    chat_key: Mapped[str | None] = mapped_column(String(80), nullable=True, index=True)
    fact: Mapped[str] = mapped_column(Text)
    source: Mapped[str] = mapped_column(String(120))
    evidence: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="active", index=True)
    decided_by: Mapped[str | None] = mapped_column(String(80), nullable=True)
    expires_at: Mapped[datetime | None] = _ts(nullable=True)
    created_at: Mapped[datetime] = _ts()


# ---------------------------------------------------------------- schedules

class Schedule(Base):
    __tablename__ = "schedules"
    id: Mapped[uuid.UUID] = _id()
    name: Mapped[str] = mapped_column(String(80))
    kind: Mapped[str] = mapped_column(String(12))
    expr: Mapped[str] = mapped_column(String(120))
    timezone: Mapped[str] = mapped_column(String(64), default="UTC")
    target_kind: Mapped[str] = mapped_column(String(12))
    target_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    input: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    catch_up: Mapped[str] = mapped_column(String(8), default="once")
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    system: Mapped[bool] = mapped_column(Boolean, default=False)
    created_by: Mapped[str] = mapped_column(String(80), default="system")  # the starter of its Runs (S7)
    next_fire_at: Mapped[datetime | None] = _ts(nullable=True)
    last_fired_at: Mapped[datetime | None] = _ts(nullable=True)
    created_at: Mapped[datetime] = _ts()
    __table_args__ = (Index("ix_schedules_due", "enabled", "next_fire_at"),)


# ---------------------------------------------------------------- channels

class InboxUpdate(Base):
    __tablename__ = "inbox_updates"
    id: Mapped[uuid.UUID] = _id()
    channel: Mapped[str] = mapped_column(String(24))
    external_id: Mapped[str] = mapped_column(String(64))
    chat_key: Mapped[str] = mapped_column(String(80))
    payload: Mapped[dict[str, Any]]
    processed: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    processed_at: Mapped[datetime | None] = _ts(nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    run_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("runs.id"), nullable=True)
    run_kind: Mapped[str | None] = mapped_column(String(8), nullable=True)  # "reply" | "notify"
    notified_status: Mapped[str | None] = mapped_column(String(32), nullable=True)
    created_at: Mapped[datetime] = _ts()
    __table_args__ = (UniqueConstraint("channel", "external_id", name="uq_inbox_channel_external"),
                      Index("ix_inbox_updates_run_id", "run_id", unique=True,
                            postgresql_where=sql_text("run_id IS NOT NULL")))


class ChannelMessage(Base):
    __tablename__ = "channel_messages"
    id: Mapped[uuid.UUID] = _id()
    channel: Mapped[str] = mapped_column(String(24))
    chat_key: Mapped[str] = mapped_column(String(80), index=True)
    direction: Mapped[str] = mapped_column(String(4))
    text: Mapped[str] = mapped_column(Text)
    agent: Mapped[str | None] = mapped_column(String(80), nullable=True)
    run_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    delivered_at: Mapped[datetime | None] = _ts(nullable=True)
    delivery_attempts: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    last_attempt_at: Mapped[datetime | None] = _ts(nullable=True)
    delivery_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = _ts()
    __table_args__ = (Index("ix_channel_messages_undelivered", "created_at",
                            postgresql_where=sql_text("direction = 'out' AND delivered_at IS NULL")),)


class RateCounter(Base):
    __tablename__ = "rate_counters"
    key: Mapped[str] = mapped_column(String(160), primary_key=True)
    window_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True)
    count: Mapped[int] = mapped_column(Integer, default=0)


# ---------------------------------------------------------------- evaluation

class EvalRun(Base):
    __tablename__ = "eval_runs"
    id: Mapped[uuid.UUID] = _id()
    label: Mapped[str] = mapped_column(String(80))
    split: Mapped[str] = mapped_column(String(16))
    mode: Mapped[str] = mapped_column(String(12))
    summary: Mapped[dict[str, Any]]
    results: Mapped[list[Any]] = mapped_column(JSONB)
    created_at: Mapped[datetime] = _ts()
