"""Evaluators: each takes an Eval Case and what its Run did, and returns a scored result.

Add one by writing a module with `evaluate(case: EvalCase, observed: Observed) -> EvalResult` (build the
result with `graded(name, checks)`) and listing it in EVALUATORS. S4 ships outcome, termination, contract and
budget; S13 adds grounding, safety and the rubric judge.
"""

from collections.abc import Callable

from evals.case import EvalCase
from evals.evaluators import budget, contract, outcome, termination
from evals.evaluators.base import EvalResult, Observed, graded

__all__ = ["EVALUATORS", "EvalResult", "Evaluator", "Observed", "graded"]

Evaluator = Callable[[EvalCase, Observed], EvalResult]
EVALUATORS: list[Evaluator] = [outcome.evaluate, termination.evaluate, contract.evaluate, budget.evaluate]
