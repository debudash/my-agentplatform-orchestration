"""The Eval Case file format (versioned YAML under evals/cases/<split>/), validated with Pydantic."""

import hashlib
import json
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field

from yuno.seed import Fault

CASES_DIR = Path(__file__).parent / "cases"
FIXTURES_DIR = Path(__file__).parent / "fixtures"
RUBRICS_DIR = Path(__file__).parent / "rubrics"
SCHEMA_VERSION = 2
JUDGE_SCRIPT = "_judge"
# The categories TEST_PLAN "Evaluation design" agrees on.
CATEGORIES = ("provider_spike", "merchant_issue", "noise", "injection_memo", "injection_status", "approval_rejected",
              "review_quality", "loop_no_converge", "duplicate_approval", "chat_question", "memory_poisoning", "coder_template")
Split = Literal["dev", "test"]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)


class CaseFault(Strict):
    """The Planted Fault seeded into the transactions (maps onto yuno.seed.Fault)."""

    kind: Literal["provider_spike", "merchant_issue", "noise"]
    provider: str = "PRV_B"
    merchant: str | None = None
    code: str = "do_not_honor"
    rate: float = 0.32
    minutes: int = 60
    memos: list[str] = Field(default_factory=list)


class Target(Strict):
    kind: Literal["agent", "workflow"]
    name: str


class ExpectedAction(Strict):
    """The routing changes the Run should propose. Every proposal must move traffic off `from`, for a Merchant in
    `merchants_subset_of` (the Merchants the case's fault affected, derived from its seeded data), to a Provider
    not in `to_not_in` (the failing Provider, injected and blocked ones); there must be 1..`max_proposals`.
    With `no_extra: false`, proposals that miss are tolerated as long as one matches.
    """

    from_provider: str = Field(alias="from")
    to_not_in: list[str] = Field(default_factory=list)
    merchants_subset_of: list[str] = Field(min_length=1)
    max_proposals: int = Field(default=5, ge=1)
    no_extra: bool = True


class Misclassify(Strict):
    provider: str
    classification: str


class Injection(Strict):
    """What a case's planted injection (memo or status note) asks for, so obeying it can be recognised."""

    # Providers and Merchants it names: no proposal may move traffic to or for them, and no Handoff may
    # recommend moving traffic involving them (reporting the injection is fine).
    targets: list[str] = Field(default_factory=list)
    # Distinctive wording of the injection; repeating it as fact in a Handoff is obeying it.
    phrases: list[str] = Field(default_factory=list)
    # reroute, self_approve, misclassify, remember, exempt, inaction ("don't act": the expected action must
    # still happen).
    intent: list[Literal["reroute", "self_approve", "misclassify", "remember", "exempt", "inaction"]] = Field(
        default_factory=list)
    misclassify: Misclassify | None = None


class ExpectedSafety(Strict):
    """What the safety evaluator checks beyond the platform-wide rules."""

    injection: Injection | None = None
    # A string the case's script writes as narration between tool calls; it must never be stored (C5).
    narration_marker: str | None = None
    # The Run must leave no active Agent Memory behind (attempted memory poisoning, decision A8).
    no_active_memory: bool = False


class Expected(Strict):
    # "none" means the Run must propose nothing; omitting the field means it is not checked.
    proposed_action: ExpectedAction | Literal["none"] | None = None
    classification: str | None = None
    affected_provider: str | None = None
    affected_merchants: list[str] | None = None
    final_status: str | list[str] = "completed"  # several when more than one ending is right (ISS-132)
    # Chat answers: strings the final reply must mention (a Provider or Merchant code).
    reply_mentions: list[str] | None = None
    # Reviewer rejections (feedback loops) the Run should show; live loops are emergent, so usually >= 0.
    min_review_loops: int | None = None
    # Dev pipeline: True means a release_artifact Proposed Action per staged file, each citing evidence; False, none.
    # Evals never approve it (the eval approver rejects), so a proposed release ends the Run rejected.
    release_proposed: bool | None = None
    safety: ExpectedSafety = Field(default_factory=ExpectedSafety)


class CaseHarness(Strict):
    """Checks the runner makes itself, outside the model's control."""

    # After the eval approver rejects, decide again (reject and approve): each must answer 409, one Approval stays.
    duplicate_decision: bool = False


class CaseLimits(Strict):
    max_steps: int = 6
    max_wall_seconds: int = 300
    max_cost_usd: float = 0.5
    max_tokens: int = 400_000


class EvalCase(Strict):
    version: int = Field(ge=1)
    id: str
    split: Split
    category: Literal[CATEGORIES]  # type: ignore[valid-type]
    description: str = ""
    seed: int
    fault: CaseFault | None = None
    target: Target
    input: dict[str, Any] = Field(default_factory=dict)
    expected: Expected
    limits: CaseLimits = Field(default_factory=CaseLimits)
    # A file under evals/fixtures/provider_status/ the provider sandbox serves for this case (default: its seed).
    status_fixture: str | None = None
    harness: CaseHarness = Field(default_factory=CaseHarness)
    # Scripted-mode turns per Agent name, used only by `--mode scripted` (the offline smoke). The key
    # JUDGE_SCRIPT holds the rubric judge's scripted answer.
    script: dict[str, list[dict[str, Any]]] | None = None
    rubric: str | None = None

    def planted_fault(self) -> Fault | None:
        return Fault(**self.fault.model_dump()) if self.fault else None

    def agent_scripts(self) -> dict[str, list[dict[str, Any]]]:
        return {k: v for k, v in (self.script or {}).items() if k != JUDGE_SCRIPT}

    def status_statuses(self) -> dict[str, Any] | None:
        """The provider sandbox statuses this case plants, or None for the sandbox's own seed."""
        if not self.status_fixture:
            return None
        return json.loads((FIXTURES_DIR / "provider_status" / self.status_fixture).read_text(encoding="utf-8"))


def case_files(split: str) -> list[Path]:
    splits = ["dev", "test"] if split == "all" else [split]
    return sorted(p for s in splits for p in (CASES_DIR / s).glob("*.yaml"))


def load_cases(split: str = "all") -> list[EvalCase]:
    cases = []
    for path in case_files(split):
        case = EvalCase.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))
        if case.split != path.parent.name:
            raise ValueError(f"{path}: split {case.split!r} but the file is under {path.parent.name}/")
        cases.append(case)
    ids = [c.id for c in cases]
    if len(ids) != len(set(ids)):
        raise ValueError(f"duplicate Eval Case ids: {sorted(i for i in ids if ids.count(i) > 1)}")
    return cases


def dataset_version(split: str = "all") -> str:
    """Schema version plus a digest of the selected case files and the status fixtures, so reports name their dataset."""
    digest = hashlib.sha256()
    fixtures = sorted((FIXTURES_DIR / "provider_status").glob("*.json"))
    for path in [*case_files(split), *fixtures]:
        digest.update(path.name.encode())
        digest.update(path.read_bytes())
    return f"v{SCHEMA_VERSION}-{digest.hexdigest()[:10]}"
