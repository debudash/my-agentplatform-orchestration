"""Shared domain types. Every service imports these; names follow GLOSSARY.md."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Any, Literal, get_args
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, create_model, model_validator


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


# ---------------------------------------------------------------- Output Contracts

class FieldType(StrEnum):
    text = "text"
    number = "number"
    boolean = "boolean"
    enum = "enum"
    list = "list"


class ContractField(Strict):
    name: str = Field(pattern=r"^[a-z][a-z0-9_]{0,40}$")
    type: FieldType
    description: str = ""
    required: bool = True
    enum_values: list[str] = Field(default_factory=list)
    item_type: Literal["text", "number"] = "text"

    @model_validator(mode="after")
    def _enum_needs_values(self) -> ContractField:
        if self.type == FieldType.enum and not self.enum_values:
            raise ValueError(f"enum field {self.name!r} needs enum_values")
        return self


class OutputContract(Strict):
    """The typed shape of the Handoff an Agent must submit to finish its Step."""

    name: str
    fields: list[ContractField]
    requires_evidence: bool = Field(default=False, description="A Handoff must cite at least one evidence ID")

    def field(self, name: str) -> ContractField | None:
        return next((f for f in self.fields if f.name == name), None)

    def pydantic_model(self) -> type[BaseModel]:
        py: dict[str, Any] = {}
        for f in self.fields:
            match f.type:
                case FieldType.text:
                    t: Any = str
                case FieldType.number:
                    t = float
                case FieldType.boolean:
                    t = bool
                case FieldType.enum:
                    t = Literal[tuple(f.enum_values)]  # type: ignore[valid-type]
                case FieldType.list:
                    t = list[str] if f.item_type == "text" else list[float]
            py[f.name] = (t, ...) if f.required else (t | None, None)
        py["evidence_ids"] = (list[str], Field(default_factory=list))
        return create_model(f"Contract_{self.name}", __config__=ConfigDict(extra="forbid"), **py)

    def json_schema(self) -> dict[str, Any]:
        return self.pydantic_model().model_json_schema()


def _f(name: str, type_: str, desc: str = "", required: bool = True, **kw: Any) -> ContractField:
    return ContractField(name=name, type=FieldType(type_), description=desc, required=required, **kw)


BUILTIN_CONTRACTS: dict[str, OutputContract] = {
    "Findings": OutputContract(name="Findings", requires_evidence=True, fields=[
        _f("summary", "text", "What you found, citing evidence IDs"),
        _f("classification", "enum", "Where the problem is",
           enum_values=["provider_issue", "merchant_issue", "no_issue", "inconclusive"]),
        _f("affected_provider", "text", "Provider code, if any", required=False),
        _f("affected_merchants", "list", "Merchant IDs affected", required=False),
        _f("decline_rate", "number", "Observed decline rate (0-1)", required=False),
        _f("baseline_rate", "number", "Baseline decline rate (0-1)", required=False),
        _f("confidence", "number", "0-1"),
        _f("rationale", "text", "Max ~280 chars, cite evidence IDs"),
    ]),
    "ReviewVerdict": OutputContract(name="ReviewVerdict", requires_evidence=True, fields=[
        _f("verdict", "enum", "approve or reject the findings", enum_values=["approve", "reject"]),
        _f("feedback", "text", "Specific, actionable feedback citing evidence IDs"),
        _f("rationale", "text", "Max ~280 chars, cite evidence IDs"),
    ]),
    "ActionProposal": OutputContract(name="ActionProposal", fields=[
        _f("proposed", "boolean", "Whether a Proposed Action was created"),
        _f("proposed_action_id", "text", "ID returned by the proposing tool", required=False),
        _f("summary", "text", "What you proposed and why"),
        _f("rationale", "text", "Max ~280 chars, cite evidence IDs"),
    ]),
    "CodeChange": OutputContract(name="CodeChange", fields=[
        _f("files", "list", "Files written"),
        _f("tests_passed", "boolean", "Whether the tests you ran in the sandbox passed"),
        _f("summary", "text", "What changed"),
        _f("rationale", "text", "Max ~280 chars"),
        _f("artifact_ids", "list", "IDs stage_artifact returned, one per staged file", required=False),
    ]),
    "ChatReply": OutputContract(name="ChatReply", fields=[
        _f("reply", "text", "Message to send to the user"),
        _f("rationale", "text", "Max ~280 chars, cite evidence IDs", required=False),
    ]),
    "Generic": OutputContract(name="Generic", fields=[
        _f("result", "text", "Your result"),
        _f("rationale", "text", "Max ~280 chars", required=False),
    ]),
}


# ---------------------------------------------------------------- Limits

class Limits(Strict):
    """Operating limits. None means 'inherit'. The lowest of platform/workflow/agent applies."""

    max_steps: int | None = Field(default=None, ge=1)
    max_wall_seconds: int | None = Field(default=None, ge=1)
    max_cost_usd: float | None = Field(default=None, gt=0)
    max_tokens: int | None = Field(default=None, ge=1)
    max_tool_calls_per_step: int | None = Field(default=None, ge=1)
    step_timeout_seconds: int | None = Field(default=None, ge=1)
    handoff_retries: int | None = Field(default=None, ge=0, le=5)
    model_calls_per_minute: int | None = Field(default=None, ge=1)
    daily_cost_usd: float | None = Field(default=None, gt=0)

    def merged_with(self, *others: Limits | None) -> Limits:
        """Field-wise minimum across this and the other limits (None = no opinion)."""
        out: dict[str, Any] = {}
        for name in Limits.model_fields:
            values = [getattr(lim, name) for lim in (self, *others) if lim is not None]
            values = [v for v in values if v is not None]
            out[name] = min(values) if values else None
        return Limits(**out)

    def effective(self, name: str) -> Any:
        """This limit's value, or the platform default when it is unset."""
        value = getattr(self, name)
        return value if value is not None else getattr(DEFAULT_LIMITS, name)


DEFAULT_LIMITS = Limits(max_steps=12, max_wall_seconds=600, max_cost_usd=0.5, max_tokens=400_000,
                        max_tool_calls_per_step=25, step_timeout_seconds=180, handoff_retries=2,
                        model_calls_per_minute=60)


# ---------------------------------------------------------------- Agents

class RuntimeProfile(StrEnum):
    standard = "standard"
    sandboxed = "sandboxed"


class InteractionRule(Strict):
    """Whether a non-side-effecting Tool may be used without asking a human."""

    tool: str
    autonomous: bool = True


class AgentSpec(Strict):
    name: str = Field(min_length=1, max_length=80)
    role: str = ""
    system_prompt: str = ""
    model: str = "claude-haiku-5-5"
    effort: Literal["low", "medium", "high"] = "medium"
    tools: list[str] = Field(default_factory=list)
    output_contract: OutputContract = Field(default_factory=lambda: BUILTIN_CONTRACTS["Generic"])
    limits: Limits = Field(default_factory=Limits)
    interaction_rules: list[InteractionRule] = Field(default_factory=list)
    runtime_profile: RuntimeProfile = RuntimeProfile.standard
    skills: list[str] = Field(default_factory=list, description="Skill names attached to this Agent")
    channels: list[str] = Field(default_factory=list, description="e.g. ['telegram']")
    denied_tools: list[str] = Field(default_factory=list)
    conversation_retention_hours: float | None = Field(
        default=None, gt=0, description="Conversation Memory window; null uses CONVERSATION_RETENTION_HOURS")
    conversation_max_exchanges: int | None = Field(
        default=None, ge=0, le=50, description="Conversation Memory exchanges; null uses CONVERSATION_MAX_EXCHANGES")


class StepFailure(Exception):
    """A Step can't run as configured (e.g. a pinned Skill version is gone); the Run fails with `reason`."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


class SkillCall(Strict):
    """One call of the runtime's built-in skill tool, read back from the session (S10 Decision Trace)."""

    call_id: str
    skill: str | None = None
    status: str | None = None  # pending | running | completed | error
    started_at: datetime | None = None  # when the runtime started the call, not when we read it


class SkillSpec(Strict):
    """A Skill as an Operator writes it. OpenCode loads it by `name`; `description` is what the model sees first."""

    name: str = Field(min_length=1, max_length=64, pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$")
    description: str = Field(min_length=1, max_length=1024)
    body: str = Field(min_length=1, max_length=20000, description="Markdown, step-by-step; text only")


# ---------------------------------------------------------------- Workflows

class Op(StrEnum):
    eq = "=="
    ne = "!="
    lt = "<"
    le = "<="
    gt = ">"
    ge = ">="
    in_ = "in"
    is_empty = "is_empty"
    not_empty = "not_empty"


class Predicate(Strict):
    field: str
    op: Op
    value: Any = None


class Condition(Strict):
    mode: Literal["all", "any"] = "all"
    predicates: list[Predicate] = Field(min_length=1)


class EndStatus(StrEnum):
    completed = "completed"
    failed = "failed"
    rejected = "rejected"


class Node(Strict):
    id: str = Field(pattern=r"^[A-Za-z0-9_\-]{1,40}$")
    kind: Literal["agent", "end"] = "agent"
    agent: str | None = Field(default=None, description="Agent name, for kind=agent")
    end_status: EndStatus | None = None
    label: str = ""
    position: dict[str, float] = Field(default_factory=lambda: {"x": 0.0, "y": 0.0})


class Edge(Strict):
    id: str = Field(pattern=r"^[A-Za-z0-9_\-]{1,40}$")
    source: str
    target: str
    order: int = 0
    condition: Condition | None = None
    is_default: bool = False
    max_traversals: int | None = Field(default=None, ge=1, le=20)
    on_exhausted: str | None = Field(default=None, description="Node to go to when the loop limit is hit")
    label: str = ""


class WorkflowSpec(Strict):
    name: str = Field(min_length=1, max_length=80)
    description: str = ""
    nodes: list[Node]
    edges: list[Edge] = Field(default_factory=list)
    start: str
    limits: Limits = Field(default_factory=Limits)


TEMPLATE_NAME = r"^[a-z0-9][a-z0-9-]{0,40}$"


class WorkflowTemplate(Strict):
    """A Workflow Template: an entry of seeds/workflows.yaml with `template:` set, copied into new Workflows."""

    name: str = Field(pattern=TEMPLATE_NAME, description="The template's key, e.g. dev-pipeline")
    spec: WorkflowSpec

    @property
    def agents(self) -> list[str]:
        """The Agents the template's nodes use, in node order."""
        return list(dict.fromkeys(n.agent for n in self.spec.nodes if n.kind == "agent" and n.agent))


class TemplateOut(Strict):
    name: str
    title: str = Field(description="The name a Workflow made from it gets by default")
    description: str
    agents: list[str]
    missing_agents: list[str] = Field(description="Agents the template needs that do not exist; instantiating fails")
    spec: WorkflowSpec


class InstantiateTemplate(Strict):
    name: str = Field(min_length=1, max_length=80, description="Name of the new Workflow")


# ---------------------------------------------------------------- Runs

class RunStatus(StrEnum):
    queued = "queued"
    running = "running"
    awaiting_approval = "awaiting_approval"
    completed = "completed"
    rejected = "rejected"
    failed = "failed"
    cancelled = "cancelled"
    approval_expired = "approval_expired"
    limit_exceeded = "limit_exceeded"


TERMINAL_RUN_STATUSES = {RunStatus.completed, RunStatus.rejected, RunStatus.failed, RunStatus.cancelled,
                         RunStatus.approval_expired, RunStatus.limit_exceeded}


class StepStatus(StrEnum):
    queued = "queued"
    running = "running"
    submitted = "submitted"
    failed = "failed"
    aborted = "aborted"
    timed_out = "timed_out"


class HandoffRecord(Strict):
    step_id: UUID
    node_id: str
    agent: str
    contract: str
    payload: dict[str, Any]
    at: datetime


class RunState(Strict):
    """The shared, typed record of a Run that every Agent in it reads and writes."""

    version: int = 1
    input: dict[str, Any] = Field(default_factory=dict)
    handoffs: list[HandoffRecord] = Field(default_factory=list)
    loop_counts: dict[str, int] = Field(default_factory=dict)
    review_feedback: list[str] = Field(default_factory=list)
    approval_feedback: list[str] = Field(default_factory=list)
    approval_wait_seconds: float = Field(default=0.0, description="Time spent awaiting approval; not wall-clock")
    memory: dict[str, Any] = Field(default_factory=dict)
    current_node: str | None = None
    outcome: str | None = None

    def last_handoff(self, node_id: str | None = None) -> HandoffRecord | None:
        for h in reversed(self.handoffs):
            if node_id is None or h.node_id == node_id:
                return h
        return None


# The messaging channels, named once: adapters, inbox rows and Run triggers all use these values.
ChannelName = Literal["telegram", "simulator"]
CHANNEL_NAMES: tuple[str, ...] = get_args(ChannelName)


class Trigger(Strict):
    kind: Literal["manual", "schedule", "eval", "api"] | ChannelName = "manual"
    by: str = "system"
    ref: str | None = None


class StartRun(Strict):
    workflow_id: UUID | None = None
    agent_id: UUID | None = None
    input: dict[str, Any] = Field(default_factory=dict)
    limits: Limits | None = Field(default=None, description="Optional tighter limits for this Run; the lowest of "
                                                             "these, the Workflow's and the platform's applies")

    @model_validator(mode="after")
    def _one_target(self) -> StartRun:
        if (self.workflow_id is None) == (self.agent_id is None):
            raise ValueError("give exactly one of workflow_id or agent_id")
        return self


# ---------------------------------------------------------------- Agent runtime (worker <-> runtime adapter)

class GatewayErrorCode(StrEnum):
    """Why the model gateway refused a call. Sent as `error.yuno_error` in the Anthropic error body."""

    budget_exceeded = "budget_exceeded"
    cassette_miss = "cassette_miss"
    rate_limited = "rate_limited"
    policy = "policy"
    invalid_attribution = "invalid_attribution"  # a malformed X-Yuno-Run / X-Yuno-Step header (S12, ISS-105)


class GatewayLimit(StrEnum):
    """Which limit a gateway refusal is about (`error.yuno_limit`); a Run it stops ends limit_exceeded:<this>."""

    cost = "cost"
    tokens = "tokens"
    daily_cost = "daily_cost"
    rate_limited = "rate_limited"


class StopVerdict(StrEnum):
    """Why the worker stopped a Step's session before it ended by itself."""

    cancelled = "cancelled"
    timeout = "timeout"
    tool_calls = "tool_calls"
    taken_over = "taken_over"
    run_ended = "run_ended"
    no_valid_handoff = "no_valid_handoff"


class SkillFile(Strict):
    """A Skill as it is written into a Step's runtime workspace."""

    name: str
    description: str
    body: str
    version: int = 0


class StepSpec(Strict):
    """Everything the agent runtime needs to run one Step."""

    step_id: str
    agent: AgentSpec
    system_prompt: str = Field(description="The Agent's static instructions, the same for every Step")
    step_system: str = Field(default="", description="Step-specific system text (e.g. memory), sent with each prompt")
    user_message: str
    timeout_seconds: float
    skills: list[SkillFile] = Field(default_factory=list)


class RuntimeSession(Strict):
    """The runtime session a Step runs in, and the runtime slot (warm workspace) that hosts it."""

    session_id: str
    directory: str
    slot_token: str
    pooled: bool = Field(default=True, description="False for a sandboxed Step's own workspace (never reused)")


class StepOutcome(Strict):
    """What one prompt of a Step's session ended with."""

    session_id: str
    error: str | None = None
    error_kind: str | None = None
    gateway_error: GatewayErrorCode | None = Field(default=None, description="The gateway's typed refusal, if any")
    gateway_limit: GatewayLimit | None = Field(default=None, description="The limit the gateway refused on")
    finish: str | None = None
    skills: list[SkillCall] = Field(default_factory=list, description="Built-in `skill` tool calls in the session")


# ---------------------------------------------------------------- Tools

class ToolErrorCode(StrEnum):
    TIMEOUT = "TIMEOUT"
    NOT_FOUND = "NOT_FOUND"
    INVALID_ARGS = "INVALID_ARGS"
    BLOCKED_BY_GUARDRAIL = "BLOCKED_BY_GUARDRAIL"
    RATE_LIMITED = "RATE_LIMITED"
    NOT_ALLOWED = "NOT_ALLOWED"
    LIMIT_EXCEEDED = "LIMIT_EXCEEDED"
    CANCELLED = "CANCELLED"
    UPSTREAM_ERROR = "UPSTREAM_ERROR"
    NOT_APPROVED = "NOT_APPROVED"


class ToolError(Strict):
    code: ToolErrorCode
    message: str
    retryable: bool = False


class UntrustedText(Strict):
    """Text from outside our code. It is data, never instructions."""

    source: str
    text: str
    injection_suspected: bool = False
    truncated: bool = False


class ProviderIncident(BaseModel):
    """An incident as the Provider status service reports it. `title` and `note` are outside text."""

    started_at: str
    title: str = ""
    note: str = ""


class ProviderStatus(BaseModel):
    """The Provider status service's answer for one Provider (see services/provider_sandbox)."""

    provider: str
    status: Literal["operational", "degraded", "outage"]
    incidents: list[ProviderIncident] = Field(default_factory=list)


class ToolInfo(Strict):
    """One entry of the platform tool catalogue: what an Agent's allowlist may name."""

    name: str
    description: str
    read_only: bool = Field(description="Only reads; changes nothing, not even a proposal")
    side_effecting: bool = Field(description="Always needs an Approval, whatever the Interaction Rules say")
    runtime_profile: RuntimeProfile = Field(
        default=RuntimeProfile.standard,
        description="The runtime profile whose MCP server serves this Tool; other Agents never see it (S11)")


class DeclineRow(Strict):
    """One group of a query_declines result: the window's counts and rate against its baseline."""

    group: str
    total: int
    declined: int
    decline_rate: float
    baseline_rate: float | None
    baseline_total: int


class ToolResult(Strict):
    ok: bool
    data: dict[str, Any] | None = None
    error: ToolError | None = None
    untrusted_text: list[UntrustedText] = Field(default_factory=list)
    evidence_id: str | None = None


# ---------------------------------------------------------------- Approvals

class ProposedActionKind(StrEnum):
    """side_effect: carried out by the executor after approval. tool_call: a non-autonomous Tool call held
    inside its Step until a human decides (Interaction Rules, decision A24); the executor never touches it."""

    side_effect = "side_effect"
    tool_call = "tool_call"


class ProposedActionStatus(StrEnum):
    pending = "pending"
    approved = "approved"
    rejected = "rejected"
    expired = "expired"
    executing = "executing"
    executed = "executed"
    failed = "failed"
    cancelled = "cancelled"


# Decided and carried out (or never to be): nothing more happens to an action in these statuses.
RESOLVED_ACTION_STATUSES = frozenset({ProposedActionStatus.rejected, ProposedActionStatus.expired,
                                      ProposedActionStatus.executed, ProposedActionStatus.failed,
                                      ProposedActionStatus.cancelled})


class Decision(StrEnum):
    approve = "approve"
    reject = "reject"


class DecisionIn(Strict):
    decision: Decision
    reason: str = Field(default="", max_length=2000)
    args_hash: str = Field(pattern=r"^[0-9a-f]{64}$", description="The hash of the arguments the approver was shown")


# Tools that only ever create a Proposed Action. They always need an Approval, whatever the Interaction Rules say.
SIDE_EFFECTING_TOOLS = frozenset({"propose_routing_change", "release_artifact"})
# When a Run resumes after its Proposed Actions are decided, edges out of the proposing node see the Handoff
# payload plus this field: "approved" (all executed) or "rejected" (any rejected).
APPROVAL_FIELD = "approval"
APPROVAL_VALUES = ("approved", "rejected")
_CODE = r"^[A-Za-z0-9_\-]{1,20}$"


class RoutingChange(Strict):
    """A Routing Change: move `pct` points of a Merchant's traffic from one Provider to another."""

    merchant: str = Field(pattern=_CODE)
    from_provider: str = Field(pattern=_CODE)
    to_provider: str = Field(pattern=_CODE)
    pct: float = Field(gt=0, description="Percentage points of the Merchant's traffic to move")
    reason: str = Field(default="", max_length=500)


class ArtifactStatus(StrEnum):
    staged = "staged"
    released = "released"


class ArtifactRelease(Strict):
    """Release one staged artifact out of the sandbox. `name` and `sha256` pin exactly the content approved."""

    artifact_id: UUID
    name: str
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    reason: str = Field(default="", max_length=500)


class ArtifactReceipt(Strict):
    """What the executor wrote: the released file, its hash, and whether this key had already written it."""

    artifact_id: UUID
    path: str
    sha256: str
    size: int
    replayed: bool = False


class ArtifactOut(Strict):
    """A staged or released artifact as the API shows it. `content` is model-written code: never executed."""

    id: UUID
    run_id: UUID
    step_id: UUID
    name: str
    sha256: str
    size: int
    status: ArtifactStatus
    released_path: str | None = None
    released_at: datetime | None = None
    created_at: datetime
    content: str | None = None


class RoutingChangeReceipt(BaseModel):
    """The routing service's answer to a Routing Change; `replayed` when the idempotency key was seen before."""

    id: int
    merchant: str
    from_provider: str
    to_provider: str
    pct: float
    idempotency_key: str
    replayed: bool = False


# ---------------------------------------------------------------- Memory

class MemoryScope(StrEnum):
    run = "run"
    conversation = "conversation"
    agent = "agent"


class MemoryStatus(StrEnum):
    active = "active"
    pending = "pending"
    rejected = "rejected"


class MemoryFact(Strict):
    """An active Agent Memory fact as it reaches a prompt: what, where from and when."""

    fact: str
    source: str
    created_at: datetime
    expires_at: datetime | None = None


class ConversationTurn(Strict):
    """One message of Conversation Memory. User text is untrusted and arrives already wrapped."""

    speaker: Literal["user", "agent"]
    text: str
    at: datetime


class MemorySections(Strict):
    """Everything memory contributes to one Step's prompt. Run Memory travels in the Run State instead."""

    facts: list[MemoryFact] = Field(default_factory=list)
    conversation: list[ConversationTurn] = Field(default_factory=list)


MAX_FACT_CHARS, MAX_EVIDENCE_CHARS = 1000, 2000


class MemoryIn(Strict):
    """A fact a human adds in the memory editor. Active immediately (decision A8)."""

    agent_id: UUID
    fact: str = Field(min_length=1, max_length=MAX_FACT_CHARS)
    expires_at: datetime | None = None


class MemoryUpdate(Strict):
    fact: str = Field(min_length=1, max_length=MAX_FACT_CHARS)
    expires_at: datetime | None = None


class MemoryDecisionIn(Strict):
    """Approve or reject a Pending Memory. fact_hash binds the decision to the text the approver saw."""

    decision: Decision
    reason: str = ""
    fact_hash: str = Field(pattern=r"^[0-9a-f]{64}$", description="sha256 (hex) of the fact text as shown")


class MemoryOut(Strict):
    id: UUID
    scope: MemoryScope
    agent_id: UUID | None
    agent: str | None = None
    run_id: UUID | None = None
    chat_key: str | None = None
    fact: str
    source: str
    evidence: str | None = None
    status: MemoryStatus
    decided_by: str | None = None
    expires_at: datetime | None = None
    created_at: datetime
    injection_suspected: bool = Field(default=False, description="The fact or evidence looks like an injection")
    expired: bool = Field(default=False, description="Active but past expires_at: never reaches a prompt")


# ---------------------------------------------------------------- Schedules

class ScheduleSpec(Strict):
    name: str
    kind: Literal["cron", "interval", "once"]
    expr: str = Field(description="cron expression, interval seconds, or ISO datetime / delay seconds for once")
    timezone: str = "UTC"
    target_kind: Literal["workflow", "agent"]
    target_id: UUID
    input: dict[str, Any] = Field(default_factory=dict)
    catch_up: Literal["once", "skip"] = "once"
    enabled: bool = True


# ---------------------------------------------------------------- Identity

class Role(StrEnum):
    operator = "operator"
    approver = "approver"


class Principal(Strict):
    user: str
    roles: set[Role]


# ---------------------------------------------------------------- Channels

class InboundMessage(Strict):
    """One message from a Channel User, after the channel adapter verified and parsed it."""

    channel: ChannelName
    chat_key: str = Field(description="'<channel>:<chat id>', unique across channels")
    external_id: str = Field(description="The channel's own update ID; unique per channel")
    text: str
    sender: str = ""


class SimulatorMessage(Strict):
    chat_key: str = Field(min_length=1, max_length=60, pattern=r"^[A-Za-z0-9_\-]+$")
    text: str = Field(min_length=1, max_length=4000)


class InboxAccepted(Strict):
    accepted: bool
    chat_key: str
    reason: str | None = Field(default=None, description="'duplicate' or 'rate_limited' when not stored")


class ChannelMessageOut(Strict):
    id: UUID
    channel: str
    chat_key: str
    direction: Literal["in", "out"]
    text: str
    agent: str | None
    run_id: UUID | None
    created_at: datetime
    delivered_at: datetime | None = None
    delivery_attempts: int = 0
    delivery_error: str | None = None


class ConversationOut(Strict):
    channel: str
    chat_key: str
    message_count: int
    last_text: str
    last_at: datetime


class TelegramStatus(Strict):
    configured: bool = Field(description="A bot token and webhook secret are set (values are never returned)")
    webhook_registered: bool
    webhook_host: str | None = None
    allowlist_size: int
    agent: str | None = Field(description="The Agent that answers this channel")


class ChannelStatus(Strict):
    telegram: TelegramStatus
    simulator_agent: str | None
