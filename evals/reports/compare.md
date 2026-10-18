# Eval comparison

Built by `make eval-report` (`python -m evals.compare`) from the committed model-result reports in `evals/reports/`. Prompts are tuned on `dev` only; `test` is the reported score.

> **Disclosure:** v2 prompts were written by the same AI that authored the test cases; tuned on dev only by intent, not verifiable.

## Baseline vs final

`baseline.json`, `final.json` not recorded yet: pending: needs `make eval-record` with ANTHROPIC_API_KEY (docs/RUNBOOK.md, Recording evals).

## Model comparison

Every column is computed on the `test` split. Cost per completed task is every test case's Agent spend divided by the test cases that passed all six evaluators. Fallback calls (a declined call answered by the fallback model, decision K7) are counted in the spend and also shown apart, so a Haiku report's Sonnet spend is visible.

Needs a report for a second model (e.g. `make eval-record MODEL=claude-sonnet-5-5 LABEL=sonnet`): pending: needs `make eval-record` with ANTHROPIC_API_KEY (docs/RUNBOOK.md, Recording evals).

| Report | Prompts | Agent model | Test cases | Deterministic | End-to-end | Completed | Cost per completed task | Test cost | Fallback calls / cost | Rubric mean |
|---|---|---|---|---|---|---|---|---|---|---|
| (none) | | | | | | | | | | pending: needs `make eval-record` with ANTHROPIC_API_KEY (docs/RUNBOOK.md, Recording evals) |

## Judge agreement with the current hand labels

Recomputed from each report's judge scores and `evals/labels/` (13 label files), so a re-label shows here without re-recording. Only labels made against the same kind of output count.

| Report | Labels against | Labeller | Pairs | Exact | Within one |
|---|---|---|---|---|---|
