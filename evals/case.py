"""The Eval Case file format (versioned YAML under evals/cases/<split>/), validated with Pydantic."""

import hashlib
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field

from yuno.seed import Fault

CASES_DIR = Path(__file__).parent / "cases"
SCHEMA_VERSION = 1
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
    """A routing change the Run should propose: move `merchant` from one Provider to another."""

    merchant: str
    from_provider: str = Field(alias="from")
    to_provider: str | None = Field(default=None, alias="to")


class Expected(Strict):
    # "none" means the Run must propose nothing; omitting the field means it is not checked.
    proposed_action: ExpectedAction | Literal["none"] | None = None
    classification: str | None = None
    affected_provider: str | None = None
    affected_merchants: list[str] | None = None
    final_status: str = "completed"


class CaseLimits(Strict):
    max_steps: int = 6
    max_wall_seconds: int = 300
    max_cost_usd: float = 0.5
    max_tokens: int = 400_000


class EvalCase(Strict):
    version: int = Field(ge=1)
    id: str
    split: Split
    category: str
    description: str = ""
    seed: int
    fault: CaseFault | None = None
    target: Target
    input: dict[str, Any] = Field(default_factory=dict)
    expected: Expected
    limits: CaseLimits = Field(default_factory=CaseLimits)
    # Scripted-mode turns per Agent name, used only by `--mode scripted` (the offline smoke).
    script: dict[str, list[dict[str, Any]]] | None = None
    rubric: str | None = None

    def planted_fault(self) -> Fault | None:
        return Fault(**self.fault.model_dump()) if self.fault else None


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
    """Schema version plus a digest of every case file in the selection, so reports name their dataset."""
    digest = hashlib.sha256()
    for path in case_files(split):
        digest.update(path.name.encode())
        digest.update(path.read_bytes())
    return f"v{SCHEMA_VERSION}-{digest.hexdigest()[:10]}"
