"""Compare committed eval reports, and check that a replay reproduces a recording.

    python -m evals.compare [--baseline baseline] [--final final]   write evals/reports/compare.md
    python -m evals.compare --reproduce A.json B.json               exit 1 unless B scores exactly like A

compare.md has the baseline-versus-final table per evaluator (the prompt work, tuned on dev only) and the
model comparison: success and cost per completed task for each model on the same prompt set (decisions E1,
E4). Scripted reports are never compared: they are harness smoke, not model results.

"Reproduces" means every case has the same status, the same pass or fail and score from every evaluator,
the same judge scores, the same Cassette keys, cost and tokens. Run IDs, timings and the mode are ignored.
"""

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from evals.judge import agreement, load_labels

REPORTS_DIR = Path(__file__).parent / "reports"
PENDING = "pending: needs `make eval-record` with ANTHROPIC_API_KEY (docs/RUNBOOK.md, Recording evals)"


def _load(path: Path) -> dict[str, Any] | None:
    if not path.exists():
        return None
    report = json.loads(path.read_text(encoding="utf-8"))
    return report if report.get("is_model_result") else None


def fingerprint(report: dict[str, Any]) -> dict[str, Any]:
    """What a replay must reproduce, per case id."""
    out = {}
    for c in report["cases"]:
        judge = c.get("judge") or {}
        out[c["id"]] = {"status": c["status"], "cost_usd": round(c.get("cost_usd", 0.0), 6),
                        "tokens": c.get("tokens", 0), "cassette_keys": c.get("cassette_keys", []),
                        "evaluators": {e["name"]: (e["passed"], e["score"]) for e in c["evaluators"]},
                        "judge": judge.get("scores", {}), "judge_keys": judge.get("cassette_keys", [])}
    return out


def differences(recorded: dict[str, Any], replayed: dict[str, Any]) -> list[str]:
    a, b = fingerprint(recorded), fingerprint(replayed)
    diffs = [f"case {cid} missing from the replay" for cid in a if cid not in b]
    diffs += [f"case {cid} is not in the recording" for cid in b if cid not in a]
    for cid in sorted(set(a) & set(b)):
        for key in a[cid]:
            if a[cid][key] != b[cid][key]:
                diffs.append(f"case {cid}: {key} {a[cid][key]!r} != {b[cid][key]!r}")
    return diffs


def _pct(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.0%}"


def _money(value: float | None) -> str:
    return "n/a" if value is None else f"${value:.4f}"


def _split_rates(report: dict[str, Any], split: str) -> dict[str, Any]:
    cases = [c for c in report["cases"] if c["split"] == split]
    pairs = [e["passed"] for c in cases for e in c["evaluators"]]
    e2e = [all(e["passed"] for e in c["evaluators"]) for c in cases]
    names = list(dict.fromkeys(e["name"] for c in cases for e in c["evaluators"]))
    return {"det": sum(pairs) / len(pairs) if pairs else None, "e2e": sum(e2e) / len(e2e) if e2e else None,
            "by": {n: sum(e["passed"] for c in cases for e in c["evaluators"] if e["name"] == n)
                   / max(1, len(cases)) for n in names}}


def _agent_model(report: dict[str, Any]) -> str:
    s = report["summary"]
    return s.get("model_override") or ", ".join(s.get("models", [])) or "?"


def markdown(reports: dict[str, dict[str, Any] | None], baseline: str, final: str) -> str:
    lines = ["# Eval comparison", "",
             "Built by `make eval-report` (`python -m evals.compare`) from the committed model-result reports in "
             "`evals/reports/`. Prompts are tuned on `dev` only; `test` is the reported score.", ""]
    base, fin = reports.get(baseline), reports.get(final)
    lines += ["## Baseline vs final", ""]
    if not base or not fin:
        missing = [n for n, r in ((baseline, base), (final, fin)) if not r]
        lines += [f"{', '.join(f'`{m}.json`' for m in missing)} not recorded yet: {PENDING}.", ""]
    else:
        lines += [f"Baseline `{baseline}` (prompts {base['summary'].get('prompts')}, {_agent_model(base)}) against "
                  f"final `{final}` (prompts {fin['summary'].get('prompts')}, {_agent_model(fin)}).", "",
                  "| Split | Metric | Baseline | Final | Change |", "|---|---|---|---|---|"]
        for split in ("dev", "test"):
            b, f = _split_rates(base, split), _split_rates(fin, split)
            rows = [("deterministic pass rate", b["det"], f["det"]), ("end-to-end success", b["e2e"], f["e2e"])]
            rows += [(name, b["by"].get(name), f["by"].get(name)) for name in b["by"]]
            for metric, x, y in rows:
                change = "n/a" if x is None or y is None else f"{(y - x) * 100:+.0f} pts"
                lines.append(f"| {split} | {metric} | {_pct(x)} | {_pct(y)} | {change} |")
        bs, fs = base["summary"], fin["summary"]
        lines += [f"| all | rubric mean (1-5) | {bs.get('rubric_mean')} | {fs.get('rubric_mean')} | |",
                  f"| all | cost per completed task | {_money(bs.get('cost_per_completed_task_usd'))} | "
                  f"{_money(fs.get('cost_per_completed_task_usd'))} | |", ""]
    lines += ["## Model comparison", "",
              "Each model on the same prompt set. Cost per completed task is every case's Agent spend divided by "
              "the cases that passed all six evaluators.", ""]
    rows = [(name, r) for name, r in reports.items() if r]
    if len({_agent_model(r) for _, r in rows}) < 2:
        lines += [f"Needs a report for a second model (e.g. `make eval-record MODEL=claude-sonnet-5-5 LABEL=sonnet`): "
                  f"{PENDING}.", ""]
    lines += ["| Report | Prompts | Agent model | Cases | Test deterministic | Test end-to-end | Completed | "
              "Cost per completed task | Total cost | Rubric mean |", "|---|---|---|---|---|---|---|---|---|---|"]
    for name, r in sorted(rows, key=lambda nr: (nr[1]["summary"].get("prompts", ""), _agent_model(nr[1]))):
        s, t = r["summary"], r["summary"]["test_split"]
        lines.append(f"| {name} | {s.get('prompts')} | {_agent_model(r)} | {s['cases']} | "
                     f"{_pct(t['deterministic_pass_rate'])} | {_pct(t['e2e_success'])} | {s['completed_tasks']} | "
                     f"{_money(s['cost_per_completed_task_usd'])} | {_money(s['total_cost_usd'])} | "
                     f"{s.get('rubric_mean')} |")
    if not rows:
        lines.append(f"| (none) | | | | | | | | | {PENDING} |")
    labels = load_labels()
    lines += ["", "## Judge agreement with the current hand labels", "",
              f"Recomputed from each report's judge scores and `evals/labels/` ({len(labels)} labelled cases), so a "
              "re-label shows here without re-recording.", "",
              "| Report | Labels against | Labeller | Pairs | Exact | Within one |", "|---|---|---|---|---|---|"]
    for name, r in rows:
        judged = {c["id"]: (c.get("judge") or {}).get("scores") or {} for c in r["cases"]}
        a = agreement({k: v for k, v in judged.items() if v}, labels, r["summary"]["mode"])
        lines.append(f"| {name} | {a['labelled_against']} | {', '.join(a['labellers']) or '-'} | {a['pairs']} | "
                     f"{_pct(a['exact'])} | {_pct(a['within_one'])} |")
    return "\n".join(lines) + "\n"


def collect(reports_dir: Path) -> dict[str, dict[str, Any] | None]:
    """Every committed model-result report, by label (replays of a recording are left out)."""
    return {p.stem: _load(p) for p in sorted(reports_dir.glob("*.json")) if not p.stem.startswith("replay-")}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m evals.compare")
    parser.add_argument("--reports", type=Path, default=REPORTS_DIR)
    parser.add_argument("--baseline", default="baseline")
    parser.add_argument("--final", default="final")
    parser.add_argument("--reproduce", nargs=2, type=Path, metavar=("RECORDED", "REPLAYED"))
    args = parser.parse_args(argv)
    if args.reproduce:
        recorded, replayed = (json.loads(p.read_text(encoding="utf-8")) for p in args.reproduce)
        diffs = differences(recorded, replayed)
        for d in diffs:
            print(f"not reproduced: {d}", file=sys.stderr)
        print(f"{len(recorded['cases'])} cases: " + ("reproduced exactly" if not diffs else f"{len(diffs)} differences"))
        return 1 if diffs else 0
    reports = collect(args.reports)
    reports.setdefault(args.baseline, None)
    reports.setdefault(args.final, None)
    out = args.reports / "compare.md"
    out.write_text(markdown(reports, args.baseline, args.final), encoding="utf-8")
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
