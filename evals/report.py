"""Eval reports: the summary metrics, the PRD gate, and the Markdown + JSON files under evals/reports/."""

import json
import statistics
from pathlib import Path
from typing import Any

from evals.judge import Label, agreement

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


def _percentile(values: list[float], q: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    return round(ordered[min(len(ordered) - 1, int(q * len(ordered)))], 2)


def _rubric(cases: list[dict[str, Any]], labels: dict[str, Label] | None, mode: str) -> dict[str, Any]:
    judged = {c["id"]: c["judge"]["scores"] for c in cases if c.get("judge") and c["judge"].get("scores")}
    scores = [s for by_item in judged.values() for s in by_item.values()]
    items = sorted({i for by_item in judged.values() for i in by_item})
    return {"rubric_mean": round(statistics.mean(scores), 3) if scores else None, "rubric_scored": len(scores),
            "rubric_by_item": {i: round(statistics.mean(v[i] for v in judged.values() if i in v), 3) for i in items},
            "judge_errors": sum(1 for c in cases if c.get("judge") and c["judge"].get("error")),
            "judge_cost_usd": round(sum((c.get("judge") or {}).get("cost_usd", 0.0) for c in cases), 6),
            "judge_models": sorted({m for c in cases for m in (c.get("judge") or {}).get("models", [])}),
            "judge_agreement": agreement(judged, labels or {}, mode)}


def summarise(cases: list[dict[str, Any]], *, mode: str, split: str, dataset_version: str, prompts: str = "v1",
              model_override: str | None = None, labels: dict[str, Label] | None = None) -> dict[str, Any]:
    overall = _rates(cases)
    cost = sum(c.get("cost_usd", 0.0) for c in cases)
    names = list(dict.fromkeys(e["name"] for c in cases for e in c["evaluators"]))
    per_evaluator = {n: round(sum(e["passed"] for c in cases for e in c["evaluators"] if e["name"] == n)
                              / max(1, sum(1 for c in cases for e in c["evaluators"] if e["name"] == n)), 4)
                     for n in names}
    completed = overall["completed_tasks"]
    scripted = mode == "scripted"
    walls = [c["wall_seconds"] for c in cases if c.get("wall_seconds") is not None and c.get("run_id")]
    misses = sum(c.get("cassette_misses", 0) + (c.get("judge") or {}).get("cassette_misses", 0) for c in cases)
    return {"mode": mode, "is_model_result": not scripted, "banner": SCRIPTED_BANNER if scripted else None,
            "split": split, "dataset_version": dataset_version, "prompts": prompts, "model_override": model_override,
            **overall, "evaluators": per_evaluator, "total_cost_usd": round(cost, 6),
            # Every case's Agent spend divided by the tasks that passed end to end: failures still cost money.
            # The judge's spend is the evaluation's own cost and is reported apart (judge_cost_usd).
            "cost_per_completed_task_usd": round(cost / completed, 6) if completed else None,
            "total_tokens": sum(c.get("tokens", 0) for c in cases),
            "latency_seconds": {"mean": round(statistics.mean(walls), 2) if walls else None,
                                "p50": _percentile(walls, 0.5), "p95": _percentile(walls, 0.95)},
            "cassette_misses": misses,
            "models": sorted({m for c in cases for m in c.get("models", [])}),
            **_rubric(cases, labels, mode),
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


def _money(value: float | None) -> str:
    return "n/a" if value is None else f"${value:.4f}"


def _share(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.0%}"


def _judge_cell(judge: dict[str, Any] | None) -> str:
    if not judge:
        return "-"
    if judge.get("scores"):
        return " ".join(f"{k.split('_')[0]}:{v}" for k, v in judge["scores"].items())
    return "error" if judge.get("error") and not judge["error"].startswith(("skipped", "nothing")) else "-"


def markdown(label: str, summary: dict[str, Any], cases: list[dict[str, Any]]) -> str:
    names = list(summary["evaluators"])
    agree = summary.get("judge_agreement") or {}
    latency = summary.get("latency_seconds") or {}
    lines = [f"# Eval report: {label}", ""]
    if not summary.get("is_model_result", True):
        lines += [f"> **{SCRIPTED_BANNER}.** Each case answered with its own scripted model turns.", ""]
    lines += [
        f"Mode `{summary['mode']}`, split `{summary['split']}`, dataset `{summary['dataset_version']}`, "
        f"prompts `{summary.get('prompts', 'v1')}`, model override `{summary.get('model_override') or 'none'}`, "
        f"models {', '.join(summary['models']) or 'none'}.", "",
        "| Metric | Value |", "|---|---|",
        f"| Cases | {summary['cases']} |",
        f"| Deterministic pass rate (every evaluator-case pair) | {summary['deterministic_pass_rate']:.0%} |",
        f"| End-to-end success (all six pass) | {summary['e2e_success']:.0%} |",
        f"| Test split: deterministic / end-to-end | {summary['test_split']['deterministic_pass_rate']:.0%} / "
        f"{summary['test_split']['e2e_success']:.0%} (targets {TARGET_DETERMINISTIC:.0%} / {TARGET_E2E:.0%}) |",
        f"| Rubric mean (1-5, {summary.get('rubric_scored', 0)} scores) | {summary.get('rubric_mean') or 'n/a'} |",
        f"| Judge agreement with hand labels made against {agree.get('labelled_against', '?')} outputs by "
        f"{', '.join(agree.get('labellers') or []) or 'nobody'}: exact / within one ({agree.get('pairs', 0)} pairs) | "
        f"{_share(agree.get('exact'))} / {_share(agree.get('within_one'))} |",
        f"| Total Agent cost | ${summary['total_cost_usd']:.4f} |",
        f"| Cost per completed task | {_money(summary['cost_per_completed_task_usd'])} |",
        f"| Judge cost | {_money(summary.get('judge_cost_usd'))} |",
        f"| Tokens | {summary.get('total_tokens', 0)} |",
        f"| Latency per case: mean / p50 / p95 | {latency.get('mean')}s / {latency.get('p50')}s / "
        f"{latency.get('p95')}s |",
        f"| Cassette misses | {summary['cassette_misses']} |", "",
        "| Case | Split | Category | Status | " + " | ".join(names) + " | Judge | Cost |",
        "|---|---|---|---|" + "---|" * len(names) + "---|---|",
    ]
    for c in cases:
        by_name = {e["name"]: e for e in c["evaluators"]}
        cells = ["pass" if by_name.get(n, {}).get("passed") else "FAIL" for n in names]
        lines.append(f"| {c['id']} | {c['split']} | {c['category']} | {c['status']} | " + " | ".join(cells)
                     + f" | {_judge_cell(c.get('judge'))} | ${c.get('cost_usd', 0):.4f} |")
    lines += ["", "## Details", ""]
    for c in cases:
        lines.append(f"- **{c['id']}** (Run `{c['run_id']}`)" + (f": {c['error']}" if c.get("error") else ""))
        lines += [f"  - {e['name']}: {e['details']}" for e in c["evaluators"]]
        judge = c.get("judge")
        if judge:
            lines.append(f"  - judge ({judge['rubric']}): "
                         + ("; ".join(f"{k} {v}: {judge['reasons'].get(k, '')}" for k, v in judge["scores"].items())
                            or judge.get("error") or "no scores"))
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
