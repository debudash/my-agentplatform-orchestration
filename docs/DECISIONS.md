# Assumptions and decisions log

Decisions made while designing the platform, with the reason for each. Architectural decisions that are hard to reverse also have an ADR in [`adr/`](adr/). Terms are defined in [`../GLOSSARY.md`](../GLOSSARY.md).

## Sources and scope

| # | Decision | Why |
|---|---|---|
| S1 | Build to **both** briefs: the Yuno project brief and the attached PDF. Nothing from either is dropped. | Reviewers may hold either brief. |
| S2 | No precedence rule between the briefs. Each conflict was resolved on its own merits (C1–C7). | One brief silently overriding the other would hide trade-offs. |
| S3 | **No cloud deployment.** Everything runs locally with one command, and the cloud is a documented production path. | Both briefs make cloud optional and require local evaluation. Railway can't isolate the code-execution sandbox (no network policies, no egress control). The production path is AWS, where each guarantee has a matching control. |

## Conflicts between the briefs

| # | Conflict | Resolution |
|---|---|---|
| C1 | Different grading weights | Build the core in Yuno-weight order (runtime, evals, safety). The PDF's end-to-end demo must never break. The UI gets full effort, built last. |
| C2 | Runtime optional (Yuno) vs. OpenClaw/OpenCode/Goose required (PDF) | Use **OpenCode**, which satisfies both. |
| C3 | Every side effect gated (Yuno) vs. configurable autonomy (PDF) | Interaction Rules can loosen non-side-effecting tools only. A Side-effecting Tool **always** requires approval. |
| C4 | Shared typed run state (Yuno) vs. agent-to-agent messages (PDF) | Both: every Handoff is a typed message and is also appended to the Run State. |
| C5 | Never store or expose chain-of-thought (Yuno) vs. live logs (PDF) | A Decision Trace (tool calls, evidence-cited rationale, routing decisions) instead of reasoning. The model gateway forces thinking display to `omitted` and rejects summaries. Narration is never stored. |
| C6 | No mocked calls vs. deterministic local fallback (both in the Yuno brief) | Live model for demos. Recorded real-model Cassettes for offline evals. A scripted model for tests. Tools are always real. |
| C7 | Memory with expiry (Yuno) vs. persistent memory (PDF) | Three scopes (Run, Conversation, Agent), each with its own retention. Agent Memory never expires by default. |

## Stack

| # | Decision | Why |
|---|---|---|
| K1 | Python 3.13 + FastAPI + Pydantic v2, managed with `uv` | Pydantic gives typed run state and the OpenAPI contract from one source. Fastest delivery. Go/Kotlin were suggested but not required ([ADR 0003](adr/0003-python-fastapi-backend.md)). |
| K2 | OpenCode in `serve` mode, driven over HTTP | Per-call system prompt, model and tools. Approval can be owned outside the runtime. Supports a custom model base URL ([ADR 0002](adr/0002-opencode-runtime-with-platform-owned-orchestration.md)). |
| K3 | React + Vite + TypeScript, React Flow, EventSource (SSE), a TS client generated from OpenAPI | A real visual builder and real-time updates, and the UI talks only to the API contract. |
| K4 | Postgres in docker compose: databases `platform`, `platform_test`, `routing` | Reliable concurrency, `jsonb`, `SKIP LOCKED`, `LISTEN/NOTIFY`. |
| K5 | Thin `make` targets (`run`, `test`, `eval`) that run inside containers | The brief names these targets. Reviewers need only git, Docker and make. |
| K6 | Telegram via verified webhook through a cloudflared tunnel | See [ADR 0001](adr/0001-telegram-as-messaging-channel.md). |
| K7 | Models: Haiku 5.5 for agents, Sonnet 5.5 as the fallback when a call is refused, Opus 5.5 as the rubric judge | Cheapest model that the evals show is good enough. The judge is a different, stronger model. |

## Architecture

| # | Decision | Why |
|---|---|---|
| A1 | The orchestrator owns the Workflow graph. OpenCode executes one Step. | Termination, approvals and idempotency stay in code we can test. |
| A2 | A fresh OpenCode session per Step | No hidden state outside the Run State. Steps can be replayed. |
| A3 | Agents finish by calling `submit_handoff`, which is validated against their Output Contract | Typed Handoffs. Current models reject forced tool choice, so the orchestrator re-prompts within the retry limit. |
| A4 | Steps are queued in Postgres and run by a separate worker | The API never blocks on a model, protecting the p95 < 500 ms target. |
| A5 | **The agent proposes, the platform executes.** Side-effecting Tools create a Proposed Action. The platform runs the exact approved arguments with an idempotency key. | What was approved is exactly what runs. Survives restarts. Never executes twice. |
| A6 | A model gateway with `live`, `replay` and `scripted` modes. It holds the API key, meters cost, enforces budgets and cleans requests for the target model. | Deterministic offline evals and adversarial tests. One place to enforce spending and reasoning-visibility rules. |
| A7 | Offline by default: with no keys set, the gateway replays Cassettes and the channel simulator replaces Telegram | Reviewable without the candidate's accounts. |
| A8 | Memory: Agent Memory proposed by an agent stays a Pending Memory until a human approves it. A human's `/remember` is active immediately. | Stops one injected message from becoming a permanent instruction. |
| A9 | Our own Postgres scheduler, idempotent on (schedule, fire time), catching up once after downtime. Targets an Agent or a Workflow. | One source of truth, no double fires. |
| A10 | Workflow edges: checked in order, an else edge, a required loop limit, structured conditions built from Output Contract fields, validated on save | Configurable, nothing to inject, broken workflows can't be saved. No parallel branches. |
| A11 | Limits enforced in code at Run, Step and Tool level, the lowest one winning, plus a lease-based watchdog | 100% termination, including after a crash. |
| A12 | Skills are OpenCode-native `SKILL.md` files, written out from the database per Agent. Text only, no scripts. | Executed by the runtime itself. |
| A13 | Tools: `query_declines`, `compute_stats`, `get_provider_status`, `propose_routing_change`, plus `remember`, `submit_handoff`, and for the Dev pipeline `read_artifact`, `release_artifact` and the sandbox's `stage_artifact`. Untrusted text is kept in a separate field and flagged. | Exceeds the required 3 tools and 2 real services. Injection is defended by design; detection is only a signal. |
| A14 | `ingress` is the only thing exposed through the tunnel. API and UI listen on 127.0.0.1. | The network layout itself enforces what is public. |
| A16 | Sandboxed Agents (Coder template) run in a separate `opencode-sandbox` container on an isolated network. It can reach only its own gateway instance (`gateway-sandbox`, ISS-123) and `sandbox-tools`, holds no secrets, uses a throwaway workspace per Step and is hardened. Code leaves it only through the approval-gated `release_artifact`. | Model-written bash must not be able to reach internal services or get around the approval gate. |
| A17 | Starting a Workflow from chat needs an explicit human command (`/triage`), parsed by code. The chat Agent may only suggest it. | A flag set by the model could be triggered by injected text; starting Workflows is a human decision, like `/remember` (A8). |
| A18 | Time a Run spends in `awaiting_approval` is excluded from its wall-clock limit (`RunState.approval_wait_seconds`). The watchdog (S3) must exclude it too. | A human taking three hours to decide must not trip a ten-minute Run limit; the limit bounds agent work, and no session is held open while waiting. |
| A19 | The Merchant cap on Routing Changes is per Run (`MAX_MERCHANTS_PER_RUN`), counted over the Run's Proposed Actions. | One tool call proposes one Merchant, so a per-action cap would always be 1. |
| A20 | `X-User`/`X-Roles` are trusted only behind an upstream auth proxy that strips any client-sent identity headers. Locally the API listens on 127.0.0.1 and the UI switcher sets them. | Header identity is only as good as the proxy that sets it; without stripping, any client could claim the approver role. |
| A21 | A Run's starter for separation of duties is `trigger.by`: the user for manual and fire-now Runs, the schedule's `created_by` for scheduled Runs, the chat for Telegram/simulator Runs (never a platform user, so any approver may decide). | Scheduling a Run must not let its creator approve its actions; chat users are not platform users. |
| A22 | Skills name Tools in backticks (`query_declines`); the save-time check finds backticked names (with or without the `yuno_` prefix) and bare names containing an underscore. | Exact, predictable detection: prose like "remember to cite" is not a Tool mention, while every real reference is caught. |
| A23 | Skill text may contain only `json` and `yaml` code blocks; any other fence, indented code, or shell-prompt line is refused, in the body and the description. | Decision A12 (text only, no scripts) enforced with an allow-list instead of a list of forbidden shells that always leaks. |
| A25 | Final statuses are `limit_exceeded:{steps, time, cost, tokens, loops, tool_calls, step_timeout, rate_limited, daily_cost}`. `tokens` and `step_timeout` are limits the PRD lists elsewhere; `rate_limited` and `daily_cost` are the Agent's `model_calls_per_minute` and `daily_cost_usd` (and the platform's daily budget), which apply in live mode only because scripted and replayed calls are not real spend. `loops` stays as a defensive status for specs stored without validation (S6 requires `on_exhausted`, so a saved Workflow ends at that node instead). The default tool-call limit per Step is 25 (the Analyst's Skill needs 10-15 plus retries). | Each status names the one limit that stopped the Run; a limit that only matters for real money never stops a test or eval Run. |
| A24 | Interaction Rules are enforced in the tools server. A call to a non-side-effecting Tool whose rule says `autonomous: false` becomes a `tool_call` Proposed Action and waits inside its Step for a decision: the Run stays `running`, the call polls the row (1 s) for up to `INTERACTION_APPROVAL_WAIT_SECONDS` (default 300, capped at the Step timeout minus 20 s). Approved, the Tool runs and its real result reaches the Agent; rejected, the Agent gets `NOT_APPROVED` with the approver's reason; no decision, `NOT_APPROVED` "no decision within N s" and the action is `expired`. The wait is added to `approval_wait_seconds` (A18). The same decision endpoint, roles, separation of duties and `args_hash` binding apply; the executor never runs tool calls. A Tool with no rule is autonomous; Side-effecting Tools keep propose → approve → execute (C3). | One approval surface for everything a human must allow, and no hidden autonomy: a rule the editor shows is a rule the platform enforces. Holding the call inside the Step keeps the Agent's context, which a new Step would lose. |
| A26 | **Sandbox artifacts and sandbox-tools (S11, refines A16).** The sandbox reaches its own gateway instance (`gateway-sandbox`) and one more service, `sandbox-tools`: a second MCP server (same image, `yuno sandbox-tools`, its own least-privilege role `yuno_sandbox_tools`) serving only `stage_artifact` and `submit_handoff`; the tools server and sandbox-tools each serve only their own runtime profile's Steps. The worker also joins the `sandbox` network to drive the sandbox's OpenCode API; it listens on no port. The Coder uses OpenCode's built-in bash/edit/write in its throwaway workspace (no `write_file`/`run_tests` platform Tools); it runs its tests itself and reports `tests_passed`. Code leaves only as text through `stage_artifact` (one file name, UTF-8 text, at most 64 KB, hashed) into the `artifacts` table. `read_artifact` returns it as `untrusted_text` with an `a-` evidence ID; `release_artifact` is Side-effecting: guarded (staged in this Run, not yet released, the latest `ReviewVerdict` citing that artifact's evidence ID approves, cited evidence), its Proposed Action pins `artifact_id`, `name` and `sha256`, and after an Approval the executor writes exactly those bytes to `data/released/<run id>/<name>` with `<name>.sha256`, idempotently. The platform never executes an artifact. One sandboxed Step runs at a time in the shared container (ISS-122), and `gateway-sandbox` serves only calls whose OpenCode session header names a running sandboxed Step and ignores `x-yuno-*` headers (ISS-123, replacing ISS-121's address check). | stage_artifact and submit_handoff must write to the database, and the sandbox must not reach the tools server or Postgres; a separate, minimal server with its own role keeps that path narrow. A reviewer, a guardrail and a human see the exact bytes that leave, pinned by hash. |
| A15 | Identity comes from upstream headers (simulated by a UI user switcher). Roles are `operator` and `approver`. No approving your own Run. | Approvals are attributable, with separation of duties. |
| A15a | Separation of duties covers memory: nobody approves a fact proposed by a Run they started. | One person can't plant and approve a standing instruction. |

## Repository

| # | Decision | Why |
|---|---|---|
| R1 | One Python package (`src/yuno/`) and one image, with a start command per service. `services/routing` and `services/provider_sandbox` sit outside it because they stand in for external systems. Only `src/yuno/runtime/` knows about OpenCode. | Domain types are defined once, so contracts can't drift. Builds are simple. Swapping the runtime touches one adapter. |

## Operations

| # | Decision | Why |
|---|---|---|
| O1 | The Decision Trace is the system of record. OpenTelemetry carries a trace ID across services, stored on the Run, with optional Jaeger (`make run-obs`). JSON logs with correlation IDs pass through a redaction filter. Prometheus `/metrics`, `/healthz`, `/readyz`. `make bench` measures p95. An ops panel in the UI. | One Run can be followed across every service. Latency and secret-hygiene targets are measured, not claimed. |

## Delivery

| # | Decision | Why |
|---|---|---|
| D1 | A narrated screen-recorded walkthrough covering every item the Yuno brief lists (segment script in `VIDEO_SCRIPT.md`). AI_USAGE.md is written during the build. Docs are written in order: decisions now, ADRs and threat model during the build, README/architecture/production after the build is frozen, video last. | Meets the required video contents with retakes kept cheap. Usage notes written at the time are accurate. |
| D3 | Documentation layout: `docs/adr/NNNN-slug.md` holds numbered architecture decision records only. Every other document lives in `docs/` under its name, unnumbered: PRD, USERS, ARCHITECTURE, DECISIONS, TEST_PLAN, DEPLOY, RUNBOOK, AI_USAGE, AI_LOG. AGENTS.md sits at the repo root. | Folder names stay accurate. AGENTS.md is where coding agents look by convention. |
| D5 | Each slice's acceptance criteria live in the PRD under "Slices & acceptance criteria": 3–8 criteria per slice, each with an ID (e.g. `S2-AC3`) and checkable by a named test or eval. A builder agent is given its slice's PRD section plus AGENTS.md. `/code-review` checks the Spec against those IDs. | One source of truth, a clear point where a builder is done, and something concrete for the Spec review to check. |
| D6 | AI_LOG.md is written two ways. Project-level Claude Code hooks (`.claude/settings.json`, calling `scripts/ai_log.py`) append factual entries when a sub-agent finishes and after every commit. A hand-written summary entry is added at the end of each slice: what was attempted, what `/code-review` found, what was fixed. | Hooks make the log complete; summaries add context a hook can't know. The logging setup is in the repo, where reviewers can see it. |
| D7 | AGENTS.md at the repo root covers: what the repo is, commands, where code goes, checkable coding standards, test-first rules tied to criterion IDs, the bug-fix protocol (four-part commit, an issue-ID comment where the fix lands, a failing test first, an issue-log entry), the slice definition of done, commit rules (no co-author trailer), and things a builder must never do. `docs/ISSUE_LOG.md` is added to the document set. | Builder sub-agents don't inherit the owner's personal instructions, and the `/code-review` Standards check needs written standards to check against. |
| D2 | ~~Horizontal build order~~ **Superseded by D4.** | Vertical slices replace building one layer at a time. |
| D4 | **Tracer bullet, then vertical slices.** S0 is the thinnest working path end to end (UI → API → worker → OpenCode → gateway → tool → Handoff → SSE), passing `make run`, `make test` and the clean-clone check. Slices S1–S14 each cut through every layer. S0 is built in the main session. Each later slice is built by one builder sub-agent in its own git worktree, then `/code-review`, then merged. Slices that don't touch each other may run two at a time. | S0 fixes the conventions once. Every slice ends in something demoable. Parallel work only where the slices don't share files. |

## Evaluation

| # | Decision | Why |
|---|---|---|
| E1 | 34 versioned Eval Cases (13 `dev`, 21 `test`) in `dev` and `test` splits. Prompts are tuned only on `dev`. | Keeps the test score honest. |
| E2 | Six deterministic evaluators (outcome, grounding, safety, termination, contract, budget) plus one rubric judge, checked against hand labels | Exceeds the required 3 + 1. Grounding and safety catch answers that look right but aren't. |
| E3 | Our own eval runner, no LangSmith | No cloud dependency may be required to evaluate. |
| E4 | The report includes baseline vs. final, and Haiku 5.5 vs. Sonnet 5.5 cost per completed task | The evals decide model choice. |
