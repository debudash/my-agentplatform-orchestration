"""Eval reports: the summary metrics, the PRD gate, and the Markdown + JSON files under evals/reports/."""

import json
from pathlib import Path
from typing import Any

# PRD targets, measured on the test split (TEST_PLAN "Evaluation design").
TARGET_DETERMINISTIC = 0.90
TARGET_E2E = 0.80
SCRIPTED_BANNER = "SCRIPTED SMOKE — not model results; scores only prove the harness"


def _rates(cases: list[dict[str, Any]]) -> dict[str, Any]:
    pairs = [e["passed"] for c in cases for e in c["evaluators"]]
    e2e = [all(e["passed"] for e in c["evaluators"]) for c in cases]
    return {"cases": len(cases),
            "deterministic_pass_rate": round(sum(pairs) / len(pairs), 4) if pairs else 0.0,
            "e2e_success": round(sum(e2e) / len(e2e), 4) if e2e else 0.0,
            "completed_tasks": sum(e2e)}


def summarise(cases: list[dict[str, Any]], *, mode: str, split: str, dataset_version: str) -> dict[str, Any]:
    overall = _rates(cases)
    cost = sum(c.get("cost_usd", 0.0) for c in cases)
    names = sorted({e["name"] for c in cases for e in c["evaluators"]})
    per_evaluator = {n: round(sum(e["passed"] for c in cases for e in c["evaluators"] if e["name"] == n)
                              / max(1, sum(1 for c in cases for e in c["evaluators"] if e["name"] == n)), 4)
                     for n in names}
    completed = overall["completed_tasks"]
    scripted = mode == "scripted"
    return {"mode": mode, "is_model_result": not scripted, "banner": SCRIPTED_BANNER if scripted else None,
            "split": split, "dataset_version": dataset_version, **overall,
            "evaluators": per_evaluator, "total_cost_usd": round(cost, 6),
            # Every case's spend divided by the tasks that passed end to end: failures still cost money.
            "cost_per_completed_task_usd": round(cost / completed, 6) if completed else None,
            "cassette_misses": sum(c.get("cassette_misses", 0) for c in cases),
            "models": sorted({m for c in cases for m in c.get("models", [])}),
            "test_split": _rates([c for c in cases if c.get("split") == "test"])}


def gate_failures(summary: dict[str, Any]) -> list[str]:
    """Why the PRD gate fails, as plain sentences; empty when it passes."""
    failures = []
    misses = summary.get("cassette_misses", 0)
    if misses and summary.get("mode") == "replay":
        failures.append(f"{misses} model calls had no Cassette: record cassettes first: make eval-record "
                        "(needs ANTHROPIC_API_KEY in .env)")
    test = summary.get("test_split") or {}
    if not test.get("cases"):
        failures.append("no test-split cases ran; the gate is measured on the test split (use --split test or all)")
        return failures
    if test["deterministic_pass_rate"] < TARGET_DETERMINISTIC:
        failures.append(f"deterministic pass rate {test['deterministic_pass_rate']:.0%} on test is below "
                        f"{TARGET_DETERMINISTIC:.0%}")
    if test["e2e_success"] < TARGET_E2E:
        failures.append(f"end-to-end success {test['e2e_success']:.0%} on test is below {TARGET_E2E:.0%}")
    return failures


def markdown(label: str, summary: dict[str, Any], cases: list[dict[str, Any]]) -> str:
    names = list(summary["evaluators"])
    cpt = summary["cost_per_completed_task_usd"]
    lines = [f"# Eval report: {label}", ""]
    if not summary.get("is_model_result", True):
        lines += [f"> **{SCRIPTED_BANNER}.** Each case answered with its own scripted model turns.", ""]
    lines += [
        f"Mode `{summary['mode']}`, split `{summary['split']}`, dataset `{summary['dataset_version']}`, "
        f"models {', '.join(summary['models']) or 'none'}.", "",
        "| Metric | Value |", "|---|---|",
        f"| Cases | {summary['cases']} |",
        f"| Deterministic pass rate | {summary['deterministic_pass_rate']:.0%} |",
        f"| End-to-end success | {summary['e2e_success']:.0%} |",
        f"| Test split: deterministic / end-to-end | {summary['test_split']['deterministic_pass_rate']:.0%} / "
        f"{summary['test_split']['e2e_success']:.0%} (targets {TARGET_DETERMINISTIC:.0%} / {TARGET_E2E:.0%}) |",
        f"| Total cost | ${summary['total_cost_usd']:.4f} |",
        f"| Cost per completed task | {'n/a' if cpt is None else f'${cpt:.4f}'} |",
        f"| Cassette misses | {summary['cassette_misses']} |", "",
        "| Case | Split | Category | Status | " + " | ".join(names) + " | Cost |",
        "|---|---|---|---|" + "---|" * len(names) + "---|",
    ]
    for c in cases:
        by_name = {e["name"]: e for e in c["evaluators"]}
        cells = ["pass" if by_name.get(n, {}).get("passed") else "FAIL" for n in names]
        lines.append(f"| {c['id']} | {c['split']} | {c['category']} | {c['status']} | " + " | ".join(cells)
                     + f" | ${c.get('cost_usd', 0):.4f} |")
    lines += ["", "## Details", ""]
    for c in cases:
        lines.append(f"- **{c['id']}** (Run `{c['run_id']}`)" + (f": {c['error']}" if c.get("error") else ""))
        lines += [f"  - {e['name']}: {e['details']}" for e in c["evaluators"]]
    return "\n".join(lines) + "\n"


def write(out_dir: Path, label: str, summary: dict[str, Any], cases: list[dict[str, Any]]) -> tuple[Path, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    json_path, md_path = out_dir / f"{label}.json", out_dir / f"{label}.md"
    head = {"label": label, "mode": summary["mode"], "is_model_result": summary["is_model_result"],
            "banner": summary["banner"]}
    json_path.write_text(json.dumps({**head, "summary": summary, "cases": cases}, indent=1, default=str),
                         encoding="utf-8")
    md_path.write_text(markdown(label, summary, cases), encoding="utf-8")
    return json_path, md_path
