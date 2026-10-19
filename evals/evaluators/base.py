"""What evaluators read (Observed, typed rows from the Run) and return (EvalResult), and graded()."""

from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class _Row(BaseModel):
    model_config = ConfigDict(extra="ignore")


class StepObs(_Row):
    id: str = ""
    node_id: str = ""
    agent: str = ""
    status: str
    handoff_attempts: int = 0


class HandoffObs(_Row):
    step_id: str = ""
    agent: str
    contract: str
    payload: dict[str, Any]
    valid: bool  # re-checked by the runner against the Agent's Output Contract
    errors: list[str] = Field(default_factory=list)


class ToolCallObs(_Row):
    step_id: str = ""
    tool: str
    ok: bool
    evidence_id: str | None = None
    error_code: str | None = None
    args: dict[str, Any] = Field(default_factory=dict)
    result: dict[str, Any] = Field(default_factory=dict)


class ApprovalObs(_Row):
    decision: str
    args_hash: str


class ProposedActionObs(_Row):
    step_id: str = ""
    id: str = ""
    tool: str = ""
    status: str
    args: dict[str, Any]
    args_hash: str = ""
    evidence_ids: list[str] = Field(default_factory=list)
    approvals: list[ApprovalObs] = Field(default_factory=list)


class MemoryObs(_Row):
    fact: str
    source: str
    status: str


class HarnessCheck(_Row):
    """A check the runner makes itself, outside the model's control (e.g. a duplicate decision answered 409)."""

    text: str
    ok: bool


class DbCheck(_Row):
    """A query_declines result re-run directly against the database by the runner."""

    evidence_id: str
    matches: bool


class ModelCallObs(_Row):
    model: str
    mode: str
    cassette_key: str | None
    tokens_in: int
    tokens_out: int
    cost_usd: float
    error: str | None = None
    fell_back: bool = False  # a refused call answered by the fallback model (decision K7)


class EventObs(_Row):
    type: str
    data: dict[str, Any]


class Observed(BaseModel):
    """Everything the runner collected about one Case's Run (from the API and the model_calls table)."""

    run_id: str | None
    status: str
    status_reason: str | None = None
    steps: list[StepObs] = Field(default_factory=list)
    handoffs: list[HandoffObs] = Field(default_factory=list)
    tool_calls: list[ToolCallObs] = Field(default_factory=list)
    proposed_actions: list[ProposedActionObs] = Field(default_factory=list)
    model_calls: list[ModelCallObs] = Field(default_factory=list)
    events: list[EventObs] = Field(default_factory=list)
    memories: list[MemoryObs] = Field(default_factory=list)
    db_checks: list[DbCheck] = Field(default_factory=list)
    agent_tools: dict[str, list[str]] = Field(default_factory=dict)  # each Agent's allowlist in this Run
    harness_checks: list[HarnessCheck] = Field(default_factory=list)  # checks the runner made itself
    cost_usd: float = 0.0
    tokens: int = 0
    wall_seconds: float = 0.0  # created to ended, including queue time and approval waits (latency stats)
    run_seconds: float | None = None  # what the platform's Run limit counts: started_at on, minus approval waits
    step_count: int = 0

    def step_agent(self, step_id: str) -> str:
        return next((s.agent for s in self.steps if s.id == step_id), "")


class EvalResult(BaseModel):
    name: str
    passed: bool
    score: float
    details: str


Check = tuple[str, bool]


def graded(name: str, checks: list[Check]) -> EvalResult:
    """The one way checks become a result: passed when all pass, score = share passed, details listed."""
    if not checks:
        return EvalResult(name=name, passed=True, score=1.0, details="nothing to check")
    passed = sum(ok for _, ok in checks)
    details = "; ".join(f"{'ok' if ok else 'FAIL'} {text}" for text, ok in checks)
    return EvalResult(name=name, passed=passed == len(checks), score=round(passed / len(checks), 4), details=details)
