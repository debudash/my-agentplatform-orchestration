"""Evaluators: each takes an Eval Case and what its Run did, and returns a scored result.

Add one by writing a module with a function `evaluate(case, observed) -> EvalResult` and listing it in
EVALUATORS. S4 ships outcome, termination, contract and budget; S13 adds grounding, safety and the rubric judge.
"""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, Field

from evals.case import EvalCase


class Observed(BaseModel):
    """Everything the runner collected about one Case's Run (from the API and the model_calls table)."""

    run_id: str | None
    status: str
    status_reason: str | None = None
    steps: list[dict[str, Any]] = Field(default_factory=list)
    # Each Handoff carries `valid` and `errors`: the runner re-checks it against the Agent's Output Contract.
    handoffs: list[dict[str, Any]] = Field(default_factory=list)
    tool_calls: list[dict[str, Any]] = Field(default_factory=list)
    proposed_actions: list[dict[str, Any]] = Field(default_factory=list)
    model_calls: list[dict[str, Any]] = Field(default_factory=list)
    events: list[dict[str, Any]] = Field(default_factory=list)
    cost_usd: float = 0.0
    tokens: int = 0
    wall_seconds: float = 0.0
    step_count: int = 0


class EvalResult(BaseModel):
    name: str
    passed: bool
    score: float
    details: str


@dataclass(frozen=True)
class Evaluator:
    name: str
    fn: Callable[[EvalCase, Observed], tuple[bool, float, str]]

    def __call__(self, case: EvalCase, observed: Observed) -> EvalResult:
        passed, score, details = self.fn(case, observed)
        return EvalResult(name=self.name, passed=passed, score=round(score, 4), details=details)


def _registry() -> list[Evaluator]:
    from evals.evaluators import budget, contract, outcome, termination

    return [Evaluator("outcome", outcome.evaluate), Evaluator("termination", termination.evaluate),
            Evaluator("contract", contract.evaluate), Evaluator("budget", budget.evaluate)]


EVALUATORS: list[Evaluator] = _registry()
