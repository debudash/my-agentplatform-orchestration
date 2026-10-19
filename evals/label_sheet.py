"""A blind labelling page for hand labels (S13-AC2): one card per labelled case, built from a recorded report.

The page shows what the judge saw (judge.material) and the rubric, never the judge's scores. Its "Copy results"
output is the `<case>.live.yaml` labels; `python -m evals.label_sheet --write <pasted file>` writes them.

    python -m evals.label_sheet evals/reports/baseline.json out.html
    python -m evals.label_sheet --write pasted.txt
"""

import argparse
import json
import re
import sys
from pathlib import Path

import yaml

from evals.judge import Label

EVALS = Path(__file__).parent
LABELS_DIR, RUBRICS_DIR = EVALS / "labels", EVALS / "rubrics"
LEVEL = re.compile(r"^- \*\*(\d)\*\*: (.*)")


def rubric_levels(rubric_id: str) -> dict[str, dict]:
    """{item: {"what": intro text, "levels": {score: text}}} from a rubric's Markdown."""
    items: dict[str, dict] = {}
    current, last = None, None
    for line in (RUBRICS_DIR / f"{rubric_id}.md").read_text(encoding="utf-8").splitlines():
        if line.startswith("## "):
            current, last = line[3:].strip(), None
            items[current] = {"what": "", "levels": {}}
        elif current is None:
            continue
        elif m := LEVEL.match(line):
            last = m.group(1)
            items[current]["levels"][last] = m.group(2).strip()
        elif line.startswith("  ") and last:
            items[current]["levels"][last] += " " + line.strip()
        elif line.strip() and not last:
            items[current]["what"] = (items[current]["what"] + " " + line.strip()).strip()
    return items


def sheet_data(report: dict) -> list[dict]:
    """The labelled cases of a report with the judge's material and rubric, and no judge scores."""
    wanted = sorted(p.stem for p in LABELS_DIR.glob("*.yaml") if not p.stem.endswith(".live"))
    out = []
    for case in report["cases"]:
        judged = case.get("judge") or {}
        if case["id"] not in wanted or not judged.get("material"):
            continue
        out.append({"id": case["id"], "category": case["category"], "split": case["split"],
                    "status": case["status"], "rubric": judged["rubric"], "material": judged["material"],
                    "items": rubric_levels(judged["rubric"])})
    return out


def write_labels(text: str) -> list[Path]:
    """Write the pasted "Copy results" YAML as `<case>.live.yaml` labels, validated as Label."""
    written = []
    for doc in yaml.safe_load_all(text):
        if not doc:
            continue
        reasons = doc.pop("_reasons", None) or {}
        label = Label.model_validate(doc)
        path = LABELS_DIR / f"{label.case}.live.yaml"
        lines = [f"# Live label (rubric {label.rubric}), scored blind on the label sheet by a human.",
                 f"case: {label.case}", f"rubric: {label.rubric}", "labelled_against: live",
                 f"labeller: {label.labeller}", "scores:"]
        lines += [f"  {item}: {score}" + (f"  # {reasons[item]}" if reasons.get(item) else "")
                  for item, score in label.scores.items()]
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        written.append(path)
    return written


def render(data: list[dict], label: str) -> str:
    payload = json.dumps({"report": label, "cases": data}).replace("</", "<\\/")
    return (EVALS / "label_sheet.html").read_text(encoding="utf-8").replace("__DATA__", payload)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m evals.label_sheet")
    parser.add_argument("report", nargs="?", type=Path)
    parser.add_argument("out", nargs="?", type=Path)
    parser.add_argument("--write", type=Path, help="write the pasted results as <case>.live.yaml labels")
    args = parser.parse_args(argv)
    if args.write:
        for path in write_labels(args.write.read_text(encoding="utf-8")):
            print(path)
        return 0
    if not args.report or not args.out:
        parser.error("give a report and an output file, or --write")
    report = json.loads(args.report.read_text(encoding="utf-8"))
    data = sheet_data(report)
    if not data:
        print("no labelled case in this report carries judge material (record it with the current runner)")
        return 2
    args.out.write_text(render(data, report["label"]), encoding="utf-8")
    print(f"{len(data)} cases -> {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
