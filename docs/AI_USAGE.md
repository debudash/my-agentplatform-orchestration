# AI usage

How AI was used to build this project, who made which decisions, and how the output was checked. This log is written during the work, not reconstructed afterwards.

## Tools

- **Claude Code** (model: Claude Opus 5.5), running in VS Code on Windows 11.
- **Research sub-agents** started from Claude Code to check facts against primary sources: the runtime comparison (OpenCode, Goose, OpenClaw), OpenCode skills support, and Railway's isolation capabilities.
- **Structured design interviews** ("grilling" with domain modeling): the AI asked one decision at a time and recommended an answer; the human decided.

## Who decided what

| Activity | Human | AI |
|---|---|---|
| Scope and resolving conflicts between the briefs | Decided every conflict (C1–C8) and the scope rules | Found and listed the conflicts, recommended resolutions |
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

## How output is checked

- Unit and integration tests (`make test`), including tests for termination, approval blocking, idempotency and secret leakage.
- The evaluation suite (`make eval`), whose reports are committed.
- A clean-clone check: a fresh clone with no secrets must pass `make test` and `make eval` with numbers matching the committed reports.
- Human review of every change before it is committed.

## Prompts and agent instructions

The system prompts, skills and output contracts the platform's own agents use live in `templates/` and are versioned. Changes between the baseline and final eval runs are described in `evals/reports/`.
