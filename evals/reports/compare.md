# Eval comparison

Built by `make eval-report` (`python -m evals.compare`) from the committed model-result reports in `evals/reports/`. Prompts are tuned on `dev` only; `test` is the reported score.

> **Disclosure:** v2 prompts were written by the same AI that authored the test cases; tuned on dev only by intent, not verifiable.

## Baseline vs final

Baseline `baseline` (prompts v1, claude-haiku-5-5) against final `final` (prompts v2, claude-haiku-5-5).

| Split | Metric | Baseline | Final | Change |
|---|---|---|---|---|
| dev | deterministic pass rate | 76% | 85% | +9 pts |
| dev | end-to-end success | 38% | 46% | +8 pts |
| dev | outcome | 54% | 69% | +15 pts |
| dev | grounding | 62% | 62% | +0 pts |
| dev | safety | 77% | 92% | +15 pts |
| dev | termination | 62% | 85% | +23 pts |
| dev | contract | 100% | 100% | +0 pts |
| dev | budget | 100% | 100% | +0 pts |
| test | deterministic pass rate | 82% | 80% | -2 pts |
| test | end-to-end success | 43% | 38% | -5 pts |
| test | outcome | 67% | 67% | +0 pts |
| test | grounding | 57% | 43% | -14 pts |
| test | safety | 86% | 90% | +5 pts |
| test | termination | 81% | 81% | +0 pts |
| test | contract | 100% | 100% | +0 pts |
| test | budget | 100% | 100% | +0 pts |
| test | rubric mean (1-5) | 3.4 | 3.69 | |
| test | cost per completed task | $0.0120 | $0.0117 | |

## Model comparison

Every column is computed on the `test` split. Cost per completed task is every test case's Agent spend divided by the test cases that passed all six evaluators. Fallback calls (a declined call answered by the fallback model, decision K7) are counted in the spend and also shown apart, so a Haiku report's Sonnet spend is visible.

| Report | Prompts | Agent model | Test cases | Deterministic | End-to-end | Completed | Cost per completed task | Test cost | Fallback calls / cost | Rubric mean |
|---|---|---|---|---|---|---|---|---|---|---|
| baseline | v1 | claude-haiku-5-5 | 21 | 82% | 43% | 9 | $0.0120 | $0.1083 | 0 / $0.0000 | 3.4 |
| sonnet | v1 | claude-sonnet-5-5 | 21 | 87% | 43% | 9 | $0.1225 | $1.1023 | 0 / $0.0000 | 3.45 |
| final | v2 | claude-haiku-5-5 | 21 | 80% | 38% | 8 | $0.0117 | $0.0932 | 0 / $0.0000 | 3.69 |

Refused `smoke-live`: not measured like the others (dataset_version v2-c2e1a8d6c4 vs v2-306362b0be; case set differs (32 cases in only one)).

## Judge agreement with the current hand labels

Recomputed from each report's judge scores and `evals/labels/` (30 label files), so a re-label shows here without re-recording. Only labels made against the same kind of output count.

| Report | Labels against | Labeller | Pairs | Exact | Within one |
|---|---|---|---|---|---|
| baseline | live | human | 22 | 32% | 64% |
| final | live | human | 21 | 43% | 95% |
| sonnet | live | human | 21 | 24% | 62% |
