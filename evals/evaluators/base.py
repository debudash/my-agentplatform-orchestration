"""What evaluators read (Observed, typed rows from the Run) and return (EvalResult), and graded()."""

from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class _Row(BaseModel):
    model_config = ConfigDict(extra="ignore")


class StepObs(_Row):
    node_id: str = ""
    agent: str = ""
    status: str
    handoff_attempts: int = 0


class HandoffObs(_Row):
    agent: str
    contract: str
    payload: dict[str, Any]
    valid: bool  # re-checked by the runner against the Agent's Output Contract
    errors: list[str] = Field(default_factory=list)


class ToolCallObs(_Row):
    tool: str
    ok: bool
    evidence_id: str | None = None


class ProposedActionObs(_Row):
    tool: str = ""
    status: str
    args: dict[str, Any]


class ModelCallObs(_Row):
    model: str
    mode: str
    cassette_key: str | None
    tokens_in: int
    tokens_out: int
    cost_usd: float
    error: str | None = None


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
    cost_usd: float = 0.0
    tokens: int = 0
    wall_seconds: float = 0.0
    step_count: int = 0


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
