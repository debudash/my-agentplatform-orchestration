# AGENTS.md

You are building the Yuno Agent Orchestration Platform, one **vertical slice** at a time. Each slice cuts through every layer (data, API, orchestrator, runtime, UI) and ends demoable.

Read before working:
- **Your slice's acceptance criteria:** [docs/PRD.md](docs/PRD.md), the "Slices & Acceptance Criteria" section. They are the spec `/code-review` checks you against.
- **Vocabulary:** [GLOSSARY.md](GLOSSARY.md). Name code, tables, API fields and comments with these terms.
- **Why things are the way they are:** [docs/DECISIONS.md](docs/DECISIONS.md) and [docs/adr/](docs/adr/). Settle any question about design against these.
- **Where a module fits:** [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Commands

`make help` lists every target. All of them run in containers. To iterate faster on Python code, run `uv run pytest tests/unit -k <name>` on the host.

## Layout

- `src/yuno/`: one Python package, one image, a start command per service. Modules: `domain` (shared Pydantic types), `db`, `api`, `orchestrator`, `runtime`, `gateway`, `tools`, `executor`, `channels`, `scheduler`, `memory`, `observability`.
- `src/yuno/runtime/` is the **only** code that knows OpenCode exists.
- `services/routing` and `services/provider_sandbox` stand in for external systems. They have their own models and never import `yuno`.
- `web/`: React + Vite + TypeScript. `web/src/api/` is generated from the OpenAPI contract; regenerate it, never hand-edit it.
- `evals/`: cases, evaluators, cassettes, runner, reports. `tests/unit`, `tests/integration`.

## Coding standards

These are checkable. Each one is a review finding when missed.

1. **Typed boundaries.** Data crossing a module, service or API boundary is a Pydantic model defined in `domain` (or the service's own models). Inside functions, plain values are fine.
2. **Glossary names.** `ProposedAction`, `Handoff`, `RunState`, `Step`, `DecisionTrace`. One concept, one name, everywhere.
3. **Safe evaluation.** Conditions run through the condition interpreter. SQL uses bound parameters in fixed queries. Subprocesses take argument lists.
4. **Tool contract.** Every tool has an input and output schema, a timeout, typed errors (`{ok:false, error:{code,message,retryable}}`), and returns outside text in an `untrusted_text` field.
5. **Side effects through the executor.** A side effect is a `ProposedAction`, carried out by `executor` with its idempotency key after an Approval.
6. **Limits in code.** Every limit is enforced by the orchestrator, gateway, MCP server or worker. Prompts may describe limits, but code enforces them.
7. **Secrets through config.** Read secrets from settings. Log through the redacting logger.
8. **Decision Trace, not reasoning.** Store tool calls, Handoffs, routing decisions, approvals and metrics. Model text between tool calls and thinking content never reach the database.
9. **Async I/O path.** API, worker, gateway and tools use async database and HTTP clients.
10. **Match the surroundings.** Follow the naming, comment density and idioms of nearby code. One module per concept. Keep comments to one line unless they record an issue fix.

## Testing

- Work **red → green**. Write the failing test from an acceptance criterion first, then make it pass.
- Name the criterion in the test: `def test_s2_ac3_unapproved_action_never_executes(...)`.
- Test **external behaviour**: HTTP responses, MCP tool results, database facts the platform guarantees. Treat internals as free to change.
- Simulate model behaviour with the **scripted** gateway mode, including misbehaviour (looping, invalid Handoffs, forbidden tools, obeying injected text).
- Integration tests use the `platform_test` database in an isolated compose project. The worker and API run in other processes, so tests cannot roll back: each test creates uniquely named data and cleans up anything that keeps acting (schedules, enabled triggers).
- The test pyramid and requirement matrix are in [docs/TEST_PLAN.md](docs/TEST_PLAN.md). Add a row for each criterion you cover.

## Bug-fix protocol

For every bug, including ones found in review:

1. Give it the next ID from [docs/ISSUE_LOG.md](docs/ISSUE_LOG.md) (`ISS-NNN`).
2. Write a test that goes **red** on the bug. Name the ID in it and add a one-line "found by" note.
3. Fix it. At the fix site, add a comment block with the ID, the issue, the root cause, and why the fix works, in a few lines.
4. Commit only the fix, with this message:
   ```
   <subject>

   Issue: <symptom, where and how it was found>
   Root cause: <why it happened>
   Fix: <what changed>
   Test: <the regression test, and how to verify by hand>
   ```
5. Add the issue log entry with the commit hash.

## Commits

- One concern per commit. Subject in the imperative, under 72 characters.
- End with the subject and body. The repository owner's rule is no `Co-Authored-By` trailer and no "Generated with" line.
- Commit what the slice built. Leave `.env` and the files in `data/` out.

## Definition of done for a slice

A slice is done when **every** item is true:
1. Every acceptance criterion for the slice has a passing test or eval that names its ID.
2. `make test` passes. From S4 on, `make eval` scores the same or better.
3. `/code-review` against the slice's start tag has no unresolved findings.
4. The slice's sections of ARCHITECTURE, RUNBOOK and TEST_PLAN describe what was built.
5. A summary entry is appended to [docs/AI_LOG.md](docs/AI_LOG.md): what was attempted, what review found, what was fixed.
6. The clean-clone check (`make clean-clone`) passes.

## Guardrails for builders

Keep these intact while you work:
- The slice's acceptance criteria stay as written. If one looks wrong, stop and report it.
- Guardrails, limits and approval checks stay at least as strict. Fix the code under test, not the test.
- Git hooks run on every commit.
- Write only inside your slice's modules and the shared files it needs (`domain`, migrations, docs). When you change a shared file, say so in your hand-back.
