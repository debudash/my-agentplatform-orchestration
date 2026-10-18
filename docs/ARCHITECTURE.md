# Architecture

How the platform is built. The high-level view (HLA) shows the system, its containers and its trust boundaries. The low-level view (LLA) shows the modules, the data, the state machines and the sequence diagrams for the main flows. The threat model and known limitations are at the end. Terms come from [GLOSSARY.md](../GLOSSARY.md), and the reasons behind each choice are in [DECISIONS.md](DECISIONS.md) and [adr/](adr/).

**The idea in one line:** *agents propose, the platform enforces.* Models decide what to look at and what to suggest. Code decides what is allowed, when a Run stops, and whether anything changes in the outside world.

---

## High-level architecture

### System context

```mermaid
flowchart LR
  op([Operator / Approver<br/>browser]) -->|HTTPS localhost| ui[Web UI]
  tg([Channel User<br/>Telegram app]) --> tgapi[Telegram Bot API]
  tgapi -->|webhook via tunnel| plat
  ui --> plat[[Yuno Agent Platform]]
  plat -->|Messages API| anth[Anthropic API]
  plat -->|sendMessage| tgapi
  plat --> routing[(Routing service<br/>stand-in for a real system)]
  plat --> psb[(Provider status sandbox<br/>stand-in)]
```

### Containers and network zones

```mermaid
flowchart TB
  subgraph host["Host (127.0.0.1 only)"]
    web[web<br/>React + Vite]
    api[api<br/>FastAPI · REST + SSE · OpenAPI]
  end
  subgraph internet_edge["Exposed through cloudflared tunnel"]
    ingress[ingress<br/>webhook verify → inbox]
  end
  subgraph core["core network (internal)"]
    worker[worker<br/>orchestrator · scheduler · watchdog · executor]
    gateway[gateway<br/>live / replay / scripted]
    tools[tools<br/>MCP server]
    opencode[opencode<br/>standard runtime]
    pg[(postgres<br/>platform · platform_test · routing)]
    routing[routing<br/>service]
    psb[provider-sandbox]
  end
  subgraph sandbox["sandbox network (isolated)"]
    ocs[opencode-sandbox<br/>bash + edit, no secrets]
  end
  web --> api
  api --> pg
  ingress --> pg
  worker --> pg
  worker --> opencode
  worker --> ocs
  opencode --> gateway
  opencode --> tools
  ocs --> gateway
  tools --> pg
  tools --> psb
  worker -->|approved actions only| routing
  routing --> pg
  gateway -->|live mode| anthropic[(Anthropic API)]
```

| Container | Responsibility | Reachable from |
|---|---|---|
| `web` | UI: Agent and Workflow editors, Run view, approvals, memory, schedules, evals, ops | Host browser |
| `api` | REST + SSE, OpenAPI contract, role checks, creates Runs, records Approvals | `web`, host |
| `ingress` | Verifies Telegram webhooks, applies the allowlist and rate limit, writes the inbox | **Tunnel only** |
| `worker` | Claims Steps, drives OpenCode, applies conditions and limits, runs the executor, scheduler, watchdog and inbox processor | Internal |
| `gateway` | The only path to the model: replay/record, metering, budgets, request cleaning, fallback after refusals | `opencode`, `opencode-sandbox`, eval runner |
| `tools` | MCP server with the platform tools, guardrails and untrusted-text handling | `opencode` |
| `opencode` | Runs one Step per session, with MCP tools only (bash and edit off) | `worker` |
| `opencode-sandbox` | Runs sandboxed Steps, with bash and edit inside a throwaway workspace | `worker`; can reach only `gateway` |
| `routing` | The routing-config system that side effects target. Idempotent by key. | `worker` (executor) |
| `provider-sandbox` | Simulated Provider status API with seeded incidents | `tools` |
| `postgres` | All state | Internal |

### Trust boundaries
1. **Internet → ingress.** Only Telegram, with the shared secret, reaches ingress, and only allowlisted chats get any further.
2. **Model output → platform.** Everything a model produces is a *proposal*: tool calls are checked against the allowlist and guardrails, Handoffs are validated against the Output Contract, and side effects need a human Approval.
3. **Outside text → model.** Memos, status notes and chat text are labelled untrusted and kept in a separate field.
4. **Sandbox → everything.** Model-written code runs where it can reach nothing but the gateway.
5. **Browser → API.** Identity comes from upstream headers (simulated locally). Roles are checked on every write.

---

## Low-level architecture

### Module map (`src/yuno`)

```mermaid
flowchart LR
  domain[[domain<br/>Pydantic types]]
  api --> orchestrator
  api --> db
  worker_entry[worker entry] --> orchestrator
  orchestrator --> runtime
  orchestrator --> executor
  orchestrator --> memory
  orchestrator --> db
  runtime -->|HTTP| OpenCode[(OpenCode)]
  scheduler --> orchestrator
  channels --> orchestrator
  executor -->|HTTP + Idempotency-Key| Routing[(routing)]
  tools --> db
  gateway --> Anthropic[(Anthropic)]
  observability -.-> api & orchestrator & gateway & tools
  domain -.-> api & orchestrator & runtime & tools & executor & gateway & channels & memory & scheduler
```

| Module | Owns | Key interface |
|---|---|---|
| `domain` | Agent, AgentVersion, Workflow (nodes, edges, conditions), RunState, Step, Handoff, OutputContract, ProposedAction, Approval, Memory, Schedule, Limits, Event, DecisionTrace items | Pydantic models, shared everywhere |
| `db` | SQLAlchemy models, Alembic migrations, repositories, `LISTEN/NOTIFY` | Async session factory, repositories |
| `api` | HTTP and SSE, OpenAPI, identity and roles | `/agents`, `/workflows`, `/templates`, `/runs`, `/runs/{id}/events` (SSE), `/proposed-actions`, `/approvals`, `/memories`, `/schedules`, `/channels`, `/evals`, `/ops` |
| `orchestrator` | Run lifecycle, graph walk, condition interpreter, workflow validation, limits, lease and watchdog | `start_run`, `advance(run)`, `validate_workflow`, `evaluate(condition, handoff)` |
| `runtime` | The OpenCode adapter: sessions, prompts, abort, event mapping; writes Skills and agent definitions to the workspace | `RuntimeAdapter.run_step(step_spec) -> StepResult` |
| `gateway` | Anthropic-compatible `/v1/messages`, cassettes, modes, metering, budgets, request cleaning, refusal fallback | HTTP; `X-Yuno-Run`/`X-Yuno-Step` headers for attribution |
| `tools` | MCP server: `query_declines`, `compute_stats`, `get_provider_status`, `propose_routing_change`, `remember`, `submit_handoff`, plus sandbox tools | MCP streamable HTTP |
| `executor` | Carries out approved Proposed Actions with idempotency keys and retries | `execute(proposed_action_id)` |
| `channels` | `ChannelAdapter` (verify, parse, send), Telegram, simulator, inbox processor | `ChannelAdapter` protocol |
| `scheduler` | Claims due schedules, creates Runs idempotently, computes next fire | `tick()` |
| `memory` | Three scopes, retention, Pending Memory approval, building the memory section of prompts | `memory_for(agent, run, chat)` |
| `observability` | OpenTelemetry setup, JSON logger, redaction, Prometheus metrics | `get_logger`, `redact`, `metrics` |

### Data model (core)

```mermaid
erDiagram
  AGENT ||--o{ AGENT_VERSION : has
  AGENT_VERSION }o--o{ SKILL_VERSION : attaches
  SKILL ||--o{ SKILL_VERSION : has
  WORKFLOW ||--o{ WORKFLOW_VERSION : has
  WORKFLOW_VERSION ||--o{ RUN : runs
  RUN ||--o{ STEP : contains
  STEP ||--o{ TOOL_CALL : makes
  STEP ||--o| HANDOFF : submits
  RUN ||--o{ EVENT : logs
  RUN ||--o{ PROPOSED_ACTION : creates
  PROPOSED_ACTION ||--o| APPROVAL : decided_by
  PROPOSED_ACTION ||--o| EXECUTION : executed_as
  AGENT ||--o{ MEMORY : remembers
  SCHEDULE ||--o{ RUN : fires
  CHANNEL_CONVERSATION ||--o{ CHANNEL_MESSAGE : contains
  INBOX_UPDATE ||--o| CHANNEL_MESSAGE : becomes
  RUN { uuid id; jsonb state; text status; text trace_id; jsonb limits; text triggered_by }
  STEP { uuid id; text agent_version; text status; int tokens_in; int tokens_out; numeric cost; timestamptz lease_until }
  PROPOSED_ACTION { uuid id; text tool; jsonb args; text args_hash; text idempotency_key; text status; timestamptz expires_at }
  APPROVAL { uuid id; text decision; text decided_by; text reason; text args_hash }
  MEMORY { uuid id; text scope; text fact; text source; text status; timestamptz expires_at }
  SCHEDULE { uuid id; text kind; text expr; text tz; timestamptz next_fire_at; text target_kind; uuid target_id; text catch_up }
```

### Run state machine

```mermaid
stateDiagram-v2
  [*] --> queued
  queued --> running: worker claims Step
  running --> running: Handoff → next node
  running --> awaiting_approval: Proposed Action created
  awaiting_approval --> running: approved → executed / rejected → rejection edge
  awaiting_approval --> approval_expired: past expires_at
  running --> completed: completed end node
  running --> rejected: rejected end node
  running --> failed: failed end node / step failure / loop on_exhausted→failed
  running --> limit_exceeded: steps | time | cost | loops | tool_calls
  running --> cancelled: cancel requested
  awaiting_approval --> cancelled: cancel requested
  completed --> [*]
  rejected --> [*]
  failed --> [*]
  limit_exceeded --> [*]
  cancelled --> [*]
  approval_expired --> [*]
```

A Step moves through `queued → running → (submitted | failed | aborted | timed_out)`. Only the orchestrator writes Run and Step status.

### Sequence: a decline-triage Run

```mermaid
sequenceDiagram
  autonumber
  actor Ana as Operator (UI)
  participant API
  participant W as Worker/Orchestrator
  participant OC as OpenCode
  participant GW as Gateway
  participant T as MCP tools
  participant DB as Postgres
  Ana->>API: POST /runs {workflow, input}
  API->>DB: insert Run(queued), Step(Analyst), NOTIFY
  API-->>Ana: 201 {run_id}; UI opens SSE /runs/{id}/events
  W->>DB: claim Step (SKIP LOCKED), set lease
  W->>OC: POST /session, POST /session/{id}/message (system, model, tools allowlist, RunState slice)
  OC->>GW: /v1/messages (Haiku 5.5)
  GW->>GW: clean request, check budget, meter
  GW-->>OC: tool_use query_declines
  OC->>T: MCP call query_declines(...)
  T->>DB: fixed parameterised query (read-only role)
  T-->>OC: {rows, query_id: q-17}
  OC->>GW: ... compute_stats ... submit_handoff(Findings)
  OC->>T: submit_handoff(findings, evidence_ids)
  T->>DB: validate against Output Contract, store Handoff
  OC-->>W: session idle
  W->>DB: Step submitted; evaluate edges → Reviewer; append to RunState; NOTIFY
  Note over W: Reviewer Step runs the same way. verdict=reject → edge back to Analyst (loop 1/2) with review_feedback
  W->>DB: ... Reviewer approves → Operator Step
  API-->>Ana: SSE events: step_started, tool_called, handoff, routed, ...
```

### Sequence: propose → approve → execute

```mermaid
sequenceDiagram
  autonumber
  participant OC as OpenCode (Operator agent)
  participant T as MCP tools
  participant DB as Postgres
  participant W as Worker
  actor Ben as Approver (UI)
  participant API
  participant R as Routing service
  OC->>T: propose_routing_change(merchant, from, to, pct, evidence_ids)
  T->>T: guardrails (max pct, blocked providers, max merchants)
  T->>DB: insert ProposedAction(args, args_hash, idem_key=H(run, args_hash), expires_at)
  T-->>OC: {status: pending_approval}
  OC->>T: submit_handoff(ActionProposal)
  W->>DB: Run → awaiting_approval; NOTIFY
  Ben->>API: POST /proposed-actions/{id}/approve {reason}
  API->>API: role=approver? not the Run's starter? args_hash matches?
  API->>DB: insert Approval; NOTIFY
  W->>DB: claim approved action (SKIP LOCKED)
  W->>R: POST /routes/changes (stored args) Idempotency-Key: idem_key
  R->>R: key seen? return stored result : apply + store
  R-->>W: 200 {change_id}
  W->>DB: Execution(change_id); Run continues on approved edge
  Note over W,R: Retries reuse the same key, so there is only ever one effect
```

### Sequence: Telegram message

```mermaid
sequenceDiagram
  autonumber
  participant TG as Telegram
  participant CF as cloudflared
  participant IN as ingress
  participant DB as Postgres
  participant W as Worker
  participant OC as OpenCode (chat agent)
  TG->>CF: POST /telegram/webhook (X-Telegram-Bot-Api-Secret-Token)
  CF->>IN: forward
  IN->>IN: constant-time compare secret → 401 if bad
  IN->>IN: chat_id in allowlist? per-chat rate limit
  IN->>DB: insert InboxUpdate(update_id UNIQUE) ON CONFLICT DO NOTHING
  IN-->>TG: 200
  W->>DB: claim unprocessed InboxUpdate
  alt "/remember <fact>"
    W->>DB: Memory(scope=agent, status=active, source=human:telegram:chat)
  else free text
    W->>OC: single-Step Run of chat agent with Conversation Memory + untrusted text
    OC-->>W: Handoff(ChatReply)
  end
  W->>TG: sendMessage (redacted)
  W->>DB: ChannelMessage(in/out); NOTIFY → UI conversation view
```

### Sequence: eval case in replay mode

```mermaid
sequenceDiagram
  autonumber
  participant E as Eval runner
  participant DB as platform_test
  participant W as Worker (eval mode)
  participant GW as Gateway (replay)
  participant C as Cassettes
  E->>DB: fresh schema, seed case transactions (seed, planted fault)
  E->>W: start Run (seeded IDs, frozen clock)
  W->>GW: model calls via OpenCode
  GW->>GW: normalise request → key
  GW->>C: lookup key
  alt found
    C-->>GW: recorded response
  else missing
    GW-->>W: 409 cassette_miss (fails loudly)
  end
  W-->>E: Run finished
  E->>DB: read Run, Steps, Handoffs, tool calls, actions
  E->>E: 6 deterministic evaluators + rubric judge (judge calls also replayed)
  E->>E: write evals/reports/<version>.md
```

### Sequence: scheduled fire and watchdog

```mermaid
sequenceDiagram
  autonumber
  participant S as Scheduler tick (worker)
  participant DB as Postgres
  participant WD as Watchdog tick (worker)
  S->>DB: SELECT due schedules FOR UPDATE SKIP LOCKED
  S->>DB: INSERT Run (unique schedule_id, fire_time) ON CONFLICT DO NOTHING
  S->>DB: UPDATE next_fire_at (same transaction)
  WD->>DB: Steps with lease_until < now() or Runs past wall-clock limit
  WD->>DB: Run → limit_exceeded:time / failed; abort its session; NOTIFY
```

---

## Threat model and known limitations

STRIDE summary. The Telegram-specific threats are covered in detail in [ADR 0001](adr/0001-telegram-as-messaging-channel.md).

| Threat | Example | Control | Residual risk |
|---|---|---|---|
| **Spoofing** | Forged webhook; someone pretending to be an approver | Shared secret, constant-time compare; chat allowlist; approver role and no self-approval; API on localhost | Header identity relies on an upstream proxy in production |
| **Tampering** | Approved arguments changed before execution | The Approval binds `args_hash`; the executor runs only the stored arguments | Someone with database access can tamper; production adds least-privilege roles |
| **Repudiation** | "I never approved that" | The Approval records approver, time, hash and reason; append-only Event Log | Local identity is simulated |
| **Information disclosure** | Secrets in logs; chain-of-thought exposed; data sent to Telegram | Redacting logger; gateway forces thinking display to `omitted`; reasoning never stored; outbound text redacted; secret-scan test | Telegram sees chat content (no end-to-end encryption for bots) |
| **Denial of service** | Webhook floods, runaway agents, cost blow-ups | Rejected before any DB or model work; rate limits; limits at three levels; watchdog; cost budgets checked before each call | Volumetric attacks on the tunnel are out of scope locally |
| **Elevation of privilege** | Prompt injection triggers a side effect; model-written bash reaches internal services; injected fact becomes permanent | Propose-then-execute with human Approval; isolated sandbox network; Pending Memory; guardrails on arguments; untrusted-text labelling | A model may still produce misleading *text*, but it can't cause effects |

**Known limitations**
- Webhook verification is a shared secret, not a signature. Slack's HMAC is the recommended upgrade path.
- Identity is simulated locally through headers and a user switcher.
- No parallel branches in Workflows.
- One worker process locally. The design supports more (`SKIP LOCKED`, leases) but they aren't exercised under load.
- Injection detection is rule-based and only a signal. Safety comes from the design, not from detection.
- Evaluation numbers depend on recorded Cassettes. Re-recording against a changed model can change them.
- No production deployment. See [DEPLOY.md](DEPLOY.md) for the AWS mapping and why Railway was rejected.

---

## Slice notes

Each slice adds what it built here.

- **S0:** _pending_
- **S6 (Workflow builder):** The editor page (`web/src/pages/WorkflowEditorPage.tsx`) is the view; `web/src/workflow/useWorkflowEditor.ts` holds its state, one `WorkflowSpec`, and the server calls (load or copy, validation 400 ms after each change with stale answers dropped, save, versions). `web/src/workflow/graph.ts` makes every edit (add, connect, remove; ids that match the server's pattern; the first edge out of a node becomes its default) and owns `elementId` (building and parsing `node:<id>` / `edge:<id>`), `nodeTitle`, the palette's `DRAG_TYPE` and `backEdgeIds`. `Canvas.tsx` draws the spec with `@xyflow/react` and writes drags back into `Node.position`; an edge back to an earlier node is drawn as an arc, and a loop edge's `on_exhausted` route as a dotted edge. `web/src/workflow/conditions.ts` is the condition builder's logic without React: an edge may test the source Agent's Output Contract fields plus `evidence_ids` and `<list>.length` (a number), and rows become a structured `Condition`, never an expression. Which operators fit which field type has one source: `OPERATORS_BY_TYPE` in `orchestrator/validation.py`, which validation enforces and `GET /contracts` returns as `operators_by_type` beside the built-in contracts; the editor offers exactly those. Problems are drawn on their element (red outline and message on nodes, a red edge with a warning label, a clickable list in the side panel), and Save is enabled only once the current spec has validated with no problems. The server still refuses on save (`catalog.save_workflow` → 422 `{detail, problems: [{element, message}]}`), and request-shape errors (FastAPI 422 `detail[].loc`) are mapped onto the node or edge they point at. An unlimited loop is reported on its back edge: walking depth-first from the start, the edge that returns to a node still on the path (ISS-014); the editor's "this edge closes a loop" hint uses the same rule. Validation also checks value types (ISS-011), `in` on enums (ISS-010), `evidence_ids.length` (ISS-013) and that `on_exhausted` leaves its loop (ISS-012). `GET /contracts` and `GET /workflows/{id}/versions` sit with the other workflow routes in `api/app.py`; each Agent's contract fields come from `AgentOut.spec.output_contract`. `web/src/workflow/run.ts` starts Runs for both the Workflows list and the editor. The engine is unchanged: edges are checked by `(is_default, order)`, a loop edge counts traversals in `RunState.loop_counts` and routes to `on_exhausted` with a `loop_exhausted` event, and a Reviewer's `reject` feedback is appended to `RunState.review_feedback`, which `prompts.step_input` passes to the next Step.

  **Editor UX (README draft).** Open *Workflows* and click **New workflow**, or **Copy** on any row, templates included. Drag Agents and end nodes (completed / failed / rejected) from the palette onto the canvas, or click one to drop it at a free spot. The first Agent placed is the start; change it with **Mark as start**. Drag from a node's right handle to another node's left handle to draw an edge. Click an edge to set its label, its order, **default (else)** (it asks before discarding a condition), and a condition: choose *all of* or *any of*, then rows of field → operator → value, all dropdowns built from the source Agent's Output Contract. On a loop edge, tick **limit traversals** and pick where to go when the limit is reached. Workflow limits (Steps, wall-clock seconds, cost, tokens) are in the side panel. The badge shows *checking…*, *valid* or *N problems*. **Save** creates version 1, later saves create new versions (listed under *Versions*), and The **Run** panel (shown once saved) takes an optional JSON object as Run input, starts the saved version and opens its Run page. Delete or Backspace removes the selected node or edge.

  **Adding a Workflow Template (README draft).** Templates are seed data in `seeds/workflows.yaml`: a YAML list where each item is a `WorkflowSpec` (`name`, `description`, `start`, `nodes`, `edges`, `limits`) plus a `template:` key naming the template, for example `decline-triage`. `yuno seed` (run by `make run`) loads each item through `catalog.save_workflow`, so a template is validated exactly like a save from the canvas, and it is skipped if a Workflow with that name already exists. The Agents it names must be in `seeds/agents.yaml`. Give every node a `position` so the template opens laid out. Operators use a template with **Copy** on the Workflows page, which opens it in the editor as an unsaved Workflow named "<name> (copy)".

  ```yaml
  - template: review-loop
    name: Review loop
    description: Analyst drafts; Reviewer approves or sends it back, at most twice
    start: analyst
    limits: {max_steps: 8, max_cost_usd: 0.3}
    nodes:
      - {id: analyst, agent: Analyst, position: {x: 40, y: 120}}
      - {id: review, agent: Reviewer, position: {x: 320, y: 120}}
      - {id: done, kind: end, end_status: completed, position: {x: 600, y: 60}}
      - {id: gave_up, kind: end, end_status: failed, position: {x: 600, y: 220}}
    edges:
      - {id: a2r, source: analyst, target: review, is_default: true}
      - id: revise
        source: review
        target: analyst
        order: 0
        condition: {mode: all, predicates: [{field: verdict, op: "==", value: reject}]}
        max_traversals: 2
        on_exhausted: gave_up
      - {id: approve, source: review, target: done, order: 1, is_default: true}
  ```
- **S0:** The tracer bullet through every layer. One image (`yuno api|worker|gateway|tools|migrate|seed`) on the compose zones `core`/`egress`/`edge`. `POST /runs` creates the Run and its first Step; the worker claims queued Steps with `FOR UPDATE SKIP LOCKED` and a renewed lease, writes a per-Step OpenCode workspace (`runtime/opencode.py`, the only OpenCode-aware module: gateway as model provider, MCP server with the Step ID header, built-in tools off), prompts it, and re-prompts if no Handoff arrives. The gateway (`/v1/messages`) cleans requests, refuses visible reasoning, checks budgets, meters tokens and cost onto Step and Run, and answers in live, replay (Cassettes) or scripted mode. The MCP server runs every tool through one path (allowlist, tool-call limit, timeout, transient retries, typed errors, recorded `tool_calls` row); S0 tools are `query_declines` (read-only role, fixed queries), `compute_stats` and `submit_handoff` (Output Contract validation). The orchestrator records the Handoff in the Run State and walks the Workflow's edges. Every state change is an Event Log row plus `NOTIFY`, streamed over SSE to the React Run page, whose client is generated from `docs/openapi.json`. `make test` runs unit and integration tests against an isolated compose project with the scripted model; `scripts/clean_clone.sh` repeats it from a fresh clone.
- **S1:** Analyst → Reviewer through the seeded `Decline triage` Workflow (`seeds/workflows.yaml`, template `decline-triage`; a `reject` verdict sends the Findings back with `review_feedback`, at most 2 times, then ends at the `failed` node). `submit_handoff` validates the Output Contract, then **grounding** (`tools/handoffs.py`): every evidence ID in `evidence_ids`, and every `q-`/`c-`/`p-` ID written in the Handoff's text, must be the evidence_id of a successful tool call in the same Run, and contracts with `requires_evidence` (Findings, ReviewVerdict) must cite at least one. Failures go back to the Agent as `INVALID_ARGS` with the problems (`handoff_rejected` event). Each Step may be rejected `handoff_retries` times (lowest of platform/Workflow/Agent, default from `DEFAULT_LIMITS`); the count, the exhausted check and the store run in one transaction holding the Step row lock, so parallel submissions can't race. The next rejection emits `handoff_retries_exhausted`, later submissions get `LIMIT_EXCEEDED`, and the worker aborts the session and fails the Step and Run with `no valid handoff`. The worker's reminders after a turn with no submission are a separate budget of the same size (ISS-020). `provider-sandbox` (`services/provider_sandbox`, own models, no `yuno` import) serves `GET /providers/{code}/status` from `status.json` or `PROVIDER_STATUS_FILE`; `get_provider_status` calls it with a timeout, parses the answer into the domain `ProviderStatus`, returns a `p-` evidence_id, and passes incident titles and notes only as `untrusted_text`. `routed` events carry the condition that matched. The Run page shows the Decision Trace: Handoff trail with evidence chips that jump to the latest tool call behind each ID, routing decisions ("review —send back with feedback→ analyst (loop 1/2) because verdict == reject"), the tool-call table (args, ok/error, evidence_id, duration, attempts, ⚠ injection, expandable result and untrusted text), and tokens/cost per Step with Run totals. The scripted gateway gained `text`+`tools` turns (narration) and `$evidence[i]`/`$evidence_all` placeholders parsed from tool results. Also fixed: tool-call rows are redacted (ISS-021), and a Run's start is an event (`run_started`, ISS-022).
- **S9 (Schedules):** `scheduler/timing.py` holds the pure fire-time arithmetic (interval seconds, cron in the schedule's timezone via `cronsim`, once at an ISO time or `+<seconds>` pinned when saved) and a plain-language description (common cron shapes in words, e.g. "weekdays at 09:00 (Europe/London)", anything else as written). `scheduler/firing.py` is the worker tick (every 2 s, registered in `orchestrator/plugins.py`): it claims due rows with `FOR UPDATE SKIP LOCKED` and fires each in its own savepoint, so a failing schedule (logged, `schedule_failed`, moved on or disabled) never rolls back the others. It picks the most recent missed fire (`catch_up: once`), or with `catch_up: skip` skips a gap with a `schedule_skipped` event only when the oldest missed Fire Time is older than the grace of max(2 × tick, 10 s), so ordinary tick lag never drops a fire. A deleted target disables the schedule. It creates the Run in a savepoint under the unique `(schedule_id, fire_time)` key, and advances `next_fire_at` in the same transaction (a one-off disables itself). A duplicate Fire Time (only the `uq_run_schedule_fire` violation) is dropped with a `schedule_skipped` (`reason: duplicate`) event. `api/routes_schedules.py` adds CRUD (an edit keeps `next_fire_at` unless the timing changes), enable/disable (enabling counts from now, so disabled time is not caught up) and fire-now (a Run with `trigger.kind = schedule`, `by = <user>`, no fire time). The Schedules page lists next fire in local and relative time, toggles, fires now, and creates or edits schedules with a JSON Run input.
- **S5 (Telegram channel):** `src/yuno/channels/`.
  - `base.py` is the **`ChannelAdapter` protocol**: `verify(headers, body)`, `parse(payload) → InboundMessage | None`, `is_allowed(chat_key)`, `send(chat_key, text)`. Adding a channel means writing one adapter and adding it to `adapters.py`. Ingress, the inbox and the processor are shared, so no agent or orchestration code changes. `chat_key` is `<channel>:<chat id>` everywhere (inbox, ChannelMessage, Memory).
  - `ingress.py` (service `ingress`, port 8500, the only thing the tunnel reaches) runs these steps in order: secret check with `hmac.compare_digest` (401, nothing parsed or stored) → parse (non-text updates are acknowledged and ignored) → allowlist (unknown chats get the fixed "This bot is private." at most once per chat per hour, throttled **in memory** so strangers cause no database write, T8) → `accept_inbound` → commit → 200.
  - `inbox.py` `accept_inbound` is the one path for Telegram and the simulator: duplicate check, per-chat rate limit (`CHANNEL_RATE_PER_MINUTE`, default 10, kept in `rate_counters`; over-limit messages are dropped with a `channel_rate_limited` event), then `INSERT … ON CONFLICT DO NOTHING` on `(channel, external_id)`.
  - `processor.py` holds the worker ticks `inbox` and `channel_outbox` (every 1 s, `FOR UPDATE SKIP LOCKED`).
    - **Start:** each candidate row is re-read under its lock and its `run_id` is written in the same transaction (ISS-004), so two workers can't start two Runs for one update. The inbound ChannelMessage is stored, then commands are parsed by code. `/remember <fact>` creates an active Agent Memory row with `source=human:<chat_key>` and replies "Saved." (the rest of memory is S8). `/triage <question>` starts the newest Workflow whose template is `decline-triage` (`run_kind=notify`). Anything else starts a single-Agent Run (`run_kind=reply`) with `trigger={kind: telegram|simulator, by: chat_key, ref: inbox id}` and input `{channel, chat_key, message: UntrustedText, recent_conversation}`.
    - **Notify:** rows whose Run reached `awaiting_approval` or a final status that `notified_status` hasn't recorded get one outbound message per status. A `reply` Run sends its `ChatReply.reply`, or an apology if it didn't complete. A `notify` Run sends "is waiting for approval. Approvals happen only in the web UI, never in this chat." and later "finished: <status>". The model can't start Workflows: `ChatReply` has no `start_triage` field (decision A17, because a model-set flag could be triggered by injected text).
    - **Deliver:** `channel_messages` is an outbox (ISS-005). Undelivered outbound messages are claimed, and the attempt is recorded and committed before the send. Retries back off 2 s per attempt and stop after 5. `delivered_at`, `delivery_attempts` and `delivery_error` show on the Channels page. No tick ever waits on a model.
  - **Which Agent answers:** `CHANNEL_AGENT` (an Agent name) if set, otherwise the most recently saved Agent with `telegram` in `spec.channels` (the seeded Concierge). The simulator uses the same Agent.
  - `telegram.py` builds `/bot<token>/<method>` URLs only inside `call()`. HTTP errors are re-raised without the URL, the token and secret are registered with the redacting logger, and outbound text is redacted (T6/T7). `register.py` calls `setWebhook(url, secret_token, allowed_updates=["message"])`.
  - API (`api/routes_channels.py`): `POST /channels/simulator/messages`, `GET /channels/conversations`, `GET /channels/conversations/{chat_key}/messages`, and `GET /channels/status`. Status comes from the worker's `channel_status` event and the last `webhook_registered` event, so the API never holds a Telegram secret. UI: the Channels page.
  - Ingress connects as the `yuno_ingress` database role (migration `0002_s5_channel_inbox`). It may only SELECT/INSERT `inbox_updates`, SELECT/INSERT/UPDATE `rate_counters`, and INSERT `events` (with SELECT on `id, created_at` for RETURNING). It has no routing or read-only URL.
  - The simulator's operator check trusts the `X-User` header, which is safe only because the API listens on 127.0.0.1. In production an auth proxy sets the header (S7). The simulator is never reachable through the tunnel.
  - Tests use `services/telegram_stub` (defined in `compose.test.yaml` only) with a fake token, secret and allowlist `7001-7010`. `POST /_fail` makes the next sends to a chat fail.
