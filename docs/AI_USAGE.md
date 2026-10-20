# AI usage

How AI was used to build this project, who made which decisions, and how the output was checked. This log is written during the work, not reconstructed afterwards.

## Tools

- **Claude Code** (model: Claude Opus 5.5), running in VS Code on Windows 11.
- **Research sub-agents** started from Claude Code to check facts against primary sources: the runtime comparison (OpenCode, Goose, OpenClaw), OpenCode skills support, and Railway's isolation capabilities.
- **Structured design interviews** ("grilling" with domain modeling): the AI asked one decision at a time and recommended an answer; the human decided.

## Who decided what

| Activity | Human | AI |
|---|---|---|
| Scope and resolving conflicts between the briefs | Decided every conflict (C1–C7) and the scope rules | Found and listed the conflicts, recommended resolutions |
| Architecture and stack | Decided every row in [DECISIONS.md](DECISIONS.md) | Researched options, laid out trade-offs, recommended an option |
| Code, tests, docs | Reviews and approves | Drafts |

Some decisions overrode the AI's recommendation or the human's own usual defaults. These are recorded as the human's calls:
- **Postgres** instead of the recommended SQLite.
- **Haiku 5.5** for agents instead of the recommended Sonnet 5.5.
- **Full scope** instead of the recommended cuts.
- **React** instead of the human's usual Streamlit.

## Where the AI was wrong, and how that was caught

| Date | What the AI claimed | What was true | How it was caught |
|---|---|---|---|
| 2026-10-17 | Extended thinking could be switched off, and narration between tool calls would need to be discarded to meet the "never store chain-of-thought" rule | On current models thinking can't be fully disabled (Opus 5.5) or needs a special mode (Sonnet 5.5). Raw chain-of-thought is never returned, and by default thinking blocks are empty. | The AI checked current Claude API documentation before choosing models, and revised the design: the gateway enforces `display: omitted` instead of disabling thinking |
| 2026-10-18 | The PRD's slice plan covered every acceptance criterion the AI wrote, but no slice owned the Agent editor UI that both briefs require (stories 1-15 had no acceptance criteria) | Agent CRUD from the UI is a must-have in the PDF brief | The integrator checked the merged UI against the briefs mid-build and added slice S6b with its own acceptance criteria |
| 2026-10-17 | Scope conflicts could be resolved with a "Yuno brief wins" rule | The human wanted each conflict made explicit and decided individually | Human correction during the design interview |
| 2026-10-18 | The grounding evaluator checked that a Proposed Action cited evidence, and passed | The check was vacuous: it passed even when the cited evidence didn't support the proposal (ISS-110; also ISS-111 and ISS-113 on derived constraints and injection) | `/code-review` of S13 |
| 2026-10-18 | Hand labels written by the AI against scripted outputs could measure judge agreement | They only grade the scripted smoke; agreement on model output needs labels made against live output, by a human (ISS-115) | `/code-review` of S13; a human then labelled 15 live cases blind |
| 2026-10-19 | Recorded Cassettes would replay offline | 45 of them missed: runtime slot paths, then tool-result order and `ls` file times, changed the request keys (ISS-133, ISS-135, ISS-136) | Running `make eval` after the first live recording |
| 2026-10-19 | Narrowing the card-number pattern for UUIDs (ISS-134) kept redaction as strict | It let `card-4111111111111111` through (ISS-138) | `/code-review` of the fixes |

## How output is checked

- Unit and integration tests (`make test`), including tests for termination, approval blocking, idempotency and secret leakage.
- The evaluation suite (`make eval`), whose reports are committed.
- A clean-clone check: a fresh clone with no secrets must pass `make test` and `make eval` with numbers matching the committed reports.
- Human review of every change before it is committed.

## Prompts and agent instructions

The system prompts, Skills and Output Contracts the platform's own Agents use are seed data: `seeds/agents.yaml`, `seeds/skills.yaml` and `seeds/workflows.yaml`, versioned as Agent and Skill versions once seeded. The eval prompt sets are `seeds/prompts/v1.yaml` (baseline, equal to the seeds) and `seeds/prompts/v2.yaml` (final). The v2 prompts were written by the same AI that wrote the Eval Cases and were tuned on `dev` only; that is disclosed in `evals/reports/compare.md`, and they gained on `dev` but not on `test`. The live judge scores were checked against blind labels a human made for 15 cases (`evals/labels/*.live.yaml`).
