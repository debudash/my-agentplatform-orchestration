# Eval comparison

Built by `make eval-report` (`python -m evals.compare`) from the committed model-result reports in `evals/reports/`. Prompts are tuned on `dev` only; `test` is the reported score.

## Baseline vs final

`baseline.json`, `final.json` not recorded yet: pending: needs `make eval-record` with ANTHROPIC_API_KEY (docs/RUNBOOK.md, Recording evals).

## Model comparison

Each model on the same prompt set. Cost per completed task is every case's Agent spend divided by the cases that passed all six evaluators.

Needs a report for a second model (e.g. `make eval-record MODEL=claude-sonnet-5-5 LABEL=sonnet`): pending: needs `make eval-record` with ANTHROPIC_API_KEY (docs/RUNBOOK.md, Recording evals).

| Report | Prompts | Agent model | Cases | Test deterministic | Test end-to-end | Completed | Cost per completed task | Total cost | Rubric mean |
|---|---|---|---|---|---|---|---|---|---|
| (none) | | | | | | | | | pending: needs `make eval-record` with ANTHROPIC_API_KEY (docs/RUNBOOK.md, Recording evals) |

## Judge agreement with the current hand labels

Recomputed from each report's judge scores and `evals/labels/` (6 labelled cases), so a re-label shows here without re-recording.

| Report | Pairs | Exact | Within one |
|---|---|---|---|
