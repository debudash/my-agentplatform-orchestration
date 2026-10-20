# Architecture

How the platform is built. The high-level view (HLA) shows the system, its containers and its trust boundaries. The low-level view (LLA) shows the modules, the data, the state machines and the sequence diagrams for the main flows. The threat model and known limitations follow the sequences, before the per-slice notes. Terms come from [GLOSSARY.md](../GLOSSARY.md), and the reasons behind each choice are in [DECISIONS.md](DECISIONS.md) and [adr/](adr/).

**The idea in one line:** *agents propose, the platform enforces.* Models decide what to look at and what to suggest. Code decides what is allowed, when a Run stops, and whether anything changes in the outside world.

---

## High-level architecture

### System context

```mermaid
flowchart LR
  op([Operator / Approver<br/>browser]) -->|http://127.0.0.1| ui[Web UI]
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
    migrate[migrate<br/>yuno migrate && yuno seed]
  end
  subgraph sandbox["sandbox network (internal; members: opencode-sandbox, gateway-sandbox, sandbox-tools, worker)"]
    ocs[opencode-sandbox<br/>bash + edit, no secrets,<br/>read-only root, own volume]
    gws[gateway-sandbox<br/>GATEWAY_SANDBOX_ONLY]
    stools[sandbox-tools<br/>MCP: stage_artifact, submit_handoff]
  end
  web --> api
  api --> pg
  ingress --> pg
  migrate --> pg
  worker --> pg
  worker --> opencode
  worker --> ocs
  opencode --> gateway
  opencode --> tools
  ocs --> gws
  ocs --> stools
  stools --> pg
  tools --> pg
  tools --> psb
  worker -->|approved actions only| routing
  worker -->|approved releases only| released[(data/released)]
  routing --> pg
  gateway -->|live mode| anthropic[(Anthropic API)]
  gws -->|live mode| anthropic
```

| Container | Responsibility | Reachable from |
|---|---|---|
| `web` | UI: Agent and Workflow editors, Run view, approvals, memory, schedules, evals, ops | Host browser |
| `api` | REST + SSE, OpenAPI contract, role checks, creates Runs, records Approvals | `web`, host |
| `ingress` | Verifies Telegram webhooks, applies the allowlist and rate limit, writes the inbox | **Tunnel only** |
| `worker` | Claims Steps, drives OpenCode, applies conditions and limits, runs the executor, scheduler, watchdog and inbox processor | Internal |
| `gateway` | The only path to the model for standard Steps: replay/record, metering, budgets, request cleaning, fallback after refusals | `opencode`, `worker`, eval runner |
| `gateway-sandbox` | A second gateway instance (`GATEWAY_SANDBOX_ONLY=true`), the only gateway on the sandbox network. It ignores every `x-yuno-*` header and accepts a call only when OpenCode's session header names a running Step of a sandboxed Agent (ISS-123); otherwise 403 `policy` | `opencode-sandbox` |
| `migrate` | One-shot: `yuno migrate && yuno seed` before the services start | none |
| `jaeger` | Optional trace UI (`make run-obs`, profile `obs`, port 16686) | Host browser |
| `tools` | MCP server with the platform tools, guardrails and untrusted-text handling; serves standard Agents only | `opencode` |
| `sandbox-tools` | The sandbox's MCP server: `stage_artifact` and `submit_handoff` only, sandboxed Agents only, through the `yuno_sandbox_tools` role (A26) | `opencode-sandbox` |
| `opencode` | Runs one Step per session, with MCP tools only (bash and edit off) | `worker` |
| `opencode-sandbox` | Runs sandboxed Steps, one at a time, with bash and edit inside a throwaway workspace on its own volume; read-only root, no capabilities, no environment | `worker`; can reach only `gateway-sandbox` and `sandbox-tools` |
| `routing` | The routing-config system that side effects target. Idempotent by key. | `worker` (executor) |
| `provider-sandbox` | Simulated Provider status API with seeded incidents | `tools` |
| `postgres` | All state | Internal |

### Trust boundaries
1. **Internet → ingress.** Only Telegram, with the shared secret, reaches ingress, and only allowlisted chats get any further.
2. **Model output → platform.** Everything a model produces is a *proposal*: tool calls are checked against the allowlist and guardrails, Handoffs are validated against the Output Contract, and side effects need a human Approval.
3. **Outside text → model.** Memos, status notes and chat text are labelled untrusted and kept in a separate field.
4. **Sandbox → everything.** Model-written code runs where it can reach nothing but `gateway-sandbox` (which serves only a running sandboxed Step, identified by OpenCode's session header, and ignores `x-yuno-*` headers; ISS-123) and `sandbox-tools`. Its code leaves only as a staged artifact, released after review and an Approval.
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
| `domain` | `AgentSpec`, `WorkflowSpec` (nodes, edges, conditions), `RunState`, `HandoffRecord`, `OutputContract`, `MemoryFact`, `ScheduleSpec`, `Limits` and the other boundary types. Proposed Actions, Approvals, Events and Steps are database rows (`db/models.py`); the Decision Trace is a view over them, not a class | Pydantic models, shared everywhere |
| `db` | SQLAlchemy models, Alembic migrations, repositories, `LISTEN/NOTIFY` | Async session factory, repositories |
| `api` | HTTP and SSE, OpenAPI, identity and roles | `/agents`, `/workflows`, `/templates`, `/runs`, `/runs/{id}/stream` and `/stream` (SSE), `/runs/{id}/events` (paged JSON), `/proposed-actions` and `POST /proposed-actions/{id}/decision`, `/memories`, `/schedules`, `/skills`, `/tools`, `/models`, `/contracts`, `/artifacts`, `/channels`, `/evals`, `/ops` |
| `orchestrator` | Run lifecycle, graph walk, condition interpreter, workflow validation, limits, lease and watchdog | `engine.create_run`, `advance(session, run, step)`, `validate_workflow`, `evaluate(condition, handoff)` |
| `runtime` | The OpenCode adapter, the only module that names it; callers import the neutral interface in `runtime/__init__.py` (types, `session_id_from`, `abort_step`, `dispose_idle`; ISS-125, enforced by a unit test): runtime slot pool (warm workspaces), sessions, prompts, abort, typed gateway errors; writes Skills and agent definitions to the slot's workspace | `create_session(StepSpec) -> RuntimeSession`, `prompt(session, spec, text) -> StepOutcome`, `abort`, `release`, `abort_step`, `dispose_idle` |
| `gateway` | Anthropic-compatible `/v1/messages`, cassettes, modes, metering, budgets, request cleaning, refusal fallback | HTTP; `X-Yuno-Run`/`X-Yuno-Step` headers for attribution |
| `tools` | MCP server: `query_declines`, `compute_stats`, `get_provider_status`, `propose_routing_change`, `remember`, `read_artifact`, `release_artifact`, `submit_handoff`; the sandbox's own server (`sandbox-tools`) serves `stage_artifact` and `submit_handoff` (`SANDBOX_TOOLS`) | MCP streamable HTTP |
| `executor` | Carries out approved Proposed Actions with idempotency keys and retries | `execute_approved`, `expire_pending` (each claim runs `execute(Claim)`) |
| `channels` | `ChannelAdapter` (verify, parse, send), Telegram, simulator, inbox processor | `ChannelAdapter` protocol |
| `scheduler` | Claims due schedules, creates Runs idempotently, computes next fire | `tick()` |
| `memory` | Three scopes, retention, Pending Memory approval, building the memory section of prompts | `memory_section`, `conversation_input` |
| `observability` | OpenTelemetry setup, JSON logger, redaction, Prometheus metrics | `get_logger`, `redact`, `metrics` |
| `skills` | Skill catalogue and versions, text-only checks, writing `SKILL.md` into a Step's workspace | Skill store and validators |
| `catalog.py`, `templates.py`, `seed.py`, `cli.py` | Tool, model and contract catalogue; Workflow Templates; seed data; the start commands (`api`, `worker`, `gateway`, `tools`, `sandbox-tools`, `ingress`, `migrate`, `seed`, `export-openapi`) | `yuno <command>` |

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
  AGENT ||--o{ MEMORY : remembers
  SCHEDULE ||--o{ RUN : fires
  RUN ||--o{ MODEL_CALL : meters
  RUN ||--o{ ARTIFACT : stages
  INBOX_UPDATE ||--o| CHANNEL_MESSAGE : becomes
  RUN { uuid id; jsonb state; text status; text trace_id; jsonb limits; text triggered_by }
  STEP { uuid id; uuid agent_version_id; text status; int tokens_in; int tokens_out; numeric cost_usd; timestamptz lease_until }
  PROPOSED_ACTION { uuid id; text tool; jsonb args; text args_hash; text idempotency_key; text status; int execution_attempts; jsonb result; timestamptz expires_at; timestamptz executed_at }
  APPROVAL { uuid id; text decision; text decided_by; text reason; text args_hash }
  MEMORY { uuid id; text scope; text fact; text source; text status; timestamptz expires_at }
  SCHEDULE { uuid id; text kind; text expr; text timezone; timestamptz next_fire_at; text target_kind; uuid target_id; text catch_up }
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
  running --> failed: failed end node / step failure / loop on_exhausted→failed / lease_lost (watchdog)
  running --> limit_exceeded: steps | time | cost | tokens | loops | tool_calls | step_timeout | rate_limited | daily_cost
  running --> cancelled: cancel requested ("cancelled by <user>")
  awaiting_approval --> cancelled: cancel requested
  completed --> [*]
  rejected --> [*]
  failed --> [*]
  limit_exceeded --> [*]
  cancelled --> [*]
  approval_expired --> [*]
```

A Step moves through `queued → running → (submitted | failed | aborted | timed_out)`. Only the orchestrator writes Run and Step status: the worker for the Step it runs, the watchdog for Steps whose worker is gone, and whichever comes second changes nothing (a Step's final write requires it to still be `running`). The reason is in `status_reason`: `limit_exceeded` carries the limit's name, `failed` carries `lease_lost`, `no valid handoff`, `cassette_miss`, `rate_limited`, an end node or a runtime error.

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
  API-->>Ana: 201 {run_id}; UI opens SSE /runs/{id}/stream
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
  OC->>T: propose_routing_change(merchant, from, to, pct, reason, evidence_ids)
  T->>T: guardrails (max pct, blocked providers, max merchants per Run, grounded evidence)
  T->>DB: insert ProposedAction(args, args_hash, idem_key=sha256(run_id:step_id:args_hash), expires_at)
  T-->>OC: {status: pending_approval, proposed_action_id}
  OC->>T: submit_handoff(ActionProposal)
  W->>DB: Run → awaiting_approval; NOTIFY (no session held open)
  Ben->>API: POST /proposed-actions/{id}/decision {approve, reason}
  API->>API: approver role? not the Run's starter? pending and not expired?
  API->>DB: insert Approval(decided_by, args_hash, created_at); action → approved; NOTIFY
  W->>DB: executor tick claims approved action with a matching Approval (SKIP LOCKED), attempts+1
  W->>R: POST /routes/changes (stored args) Idempotency-Key: idem_key
  R->>R: key seen? same hash → original change : different hash → 422 : apply + store
  R-->>W: 201/200 {id}
  W->>DB: action → executed(result); when every action of the Step is decided, route on Handoff + {approval}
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
  E->>DB: reload payments.transactions from the case seed and Planted Fault (frozen clock)
  E->>W: start Run through the API (POST /runs)
  W->>GW: model calls via OpenCode
  GW->>GW: normalise request → key
  GW->>C: lookup key
  alt found
    C-->>GW: recorded response
  else missing
    GW-->>W: 400 cassette_miss (final; fails loudly)
  end
  W-->>E: Run finished
  E->>DB: read Run, Steps, Handoffs, tool calls, actions
  E->>DB: re-run each query_declines call directly (grounding truth)
  E->>E: six deterministic evaluators (outcome, grounding, safety, termination, contract, budget)
  E->>GW: rubric judge (Opus 5.5, X-Yuno-Purpose: judge) → Cassette like any call
  E->>E: write evals/reports/<label>.md + .json, eval_runs row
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
  WD->>DB: running Steps with lease_until < now() (SKIP LOCKED)
  WD->>DB: Step failed:lease_lost; Run failed:lease_lost (limit_exceeded:time if past its wall clock); NOTIFY
  WD->>DB: running Runs whose (now − started_at − approval_wait_seconds) > max_wall_seconds
  WD->>DB: their running Step aborted; Run limit_exceeded:time; NOTIFY
  WD->>WD: abort the OpenCode session, retire its runtime slot (after commit)
```

### Observability: one trace per Run

The Decision Trace (events, tool calls, model calls) is the system of record; OpenTelemetry ties the services' own work to it. `Run.trace_id` is a real OTel trace ID. Span IDs for the Run's root span and for each Step's span are derived from their row IDs (first 8 bytes), so a service that only learns the Step can attach under the right parent without any shared state.

```mermaid
sequenceDiagram
  autonumber
  participant C as Client
  participant API
  participant W as Worker
  participant OC as OpenCode
  participant G as Gateway
  participant T as Tools (MCP)
  participant R as Routing
  C->>API: POST /runs (traceparent optional)
  API->>API: create_run: span "run" (id from Run ID) in the request's trace, or a new trace → Run.trace_id
  W->>W: span "step" (id from Step ID), child of "run"; trace_id in step_started
  W->>OC: prompt (traceparent, unused by OpenCode)
  OC->>G: /v1/messages (no traceparent; session header)
  G->>G: attribute to Step → span "gateway.messages" under "step"; trace_id in model_call
  OC->>T: MCP tool call (X-Yuno-Step header)
  T->>T: span "tool <name>" under "step"; trace_id in tool_call
  W->>R: executor: span "execute <tool>" under the proposing Step; POST /routes/changes (traceparent)
  R->>R: stores traceparent on route_changes; JSON log line carries trace_id
```

- **Export and cost:** `setup_tracing(service)` installs the OTel SDK provider (and FastAPI instrumentation) only when `OTEL_EXPORTER_OTLP_ENDPOINT` is set (`make run-obs` → Jaeger). Without it, spans are plain span contexts with the same derived IDs and a small ASGI middleware adopts an incoming `traceparent`: the trace ID still flows, at no measurable cost (ISS-104). There is no global httpx instrumentation: `tracing.headers_for(url)` adds `traceparent` only for the platform's own hosts (from settings), on the worker's OpenCode calls, the provider-status tool and the executor's routing call; Anthropic and Telegram never receive it. Health, readiness and metrics requests are never traced. Routing opens its own `routing.apply_change` span from the stored `traceparent` (minimal OTel in `services/jsonlog.py`, exporting only under `run-obs`), and the executor sends `X-Yuno-Run`/`X-Yuno-Step`, so routing's log lines carry the Run and Step.
- **Gateway:** `_JoinRunTrace` is plain ASGI middleware on `/v1/messages`: it resolves the attribution once (shared with the handler via `request.state`), refuses a malformed `X-Yuno-Step`/`X-Yuno-Run` with a 400 (ISS-105), and keeps the `gateway.messages` span open until the response body is sent (ISS-106).
- **Logs:** every service logs one JSON object per line through one root handler with the redacting formatter (uvicorn's handlers are removed so its lines go through it too). Fields: `ts level service logger msg run_id step_id trace_id` plus any `fields`. `trace_id` is the context variable set by the worker, gateway and tools after attribution, else the active span's. `routing` and `provider-sandbox` don't import `yuno`; they use `services/jsonlog.py` (same shape and patterns, loaded with `--log-config services/log_config.json`) and take `trace_id` from the incoming `traceparent`.
- **Metrics:** API `/metrics` is computed from the database at scrape time (the worker exposes no port: Steps, tool calls, the executor and approvals are all rows): `yuno_runs_total{status}`, `yuno_runs_active{status}`, `yuno_step_duration_seconds` (histogram), `yuno_tool_calls_total{tool,ok}`, `yuno_model_calls_total{mode,model,status}`, `yuno_model_fallbacks_total`, `yuno_tokens_total{mode,direction}`, `yuno_cost_usd_total{mode}`, `yuno_queue_depth`, `yuno_approvals_pending`, `yuno_memories_pending`, `yuno_proposed_actions{status}`. The `model` label is a priced model's name or `other`. Model calls, tokens and cost have this one source (the `model_calls` rows). Gateway `/metrics` has only what the database lacks: `yuno_gateway_model_call_seconds{mode}` (histogram), `yuno_gateway_budget_refusals_total{limit}` (the refusal's typed `yuno_limit`: `cost`, `tokens`, `daily_cost`, `rate_limited`), `yuno_gateway_upstream_retries_total{status}`, `yuno_gateway_cassette_misses_total`.
- **Health:** `/healthz` is liveness. API `/readyz` is the database check plus the last known gateway status (`api/health.py`: callers never wait on the gateway; a stale answer starts one background refresh, ISS-103), and reports the gateway's own mode, since only it knows whether a key is set; 503 with the failing check otherwise. Gateway `/readyz` checks the database.
- **Status endpoints:** `GET /runs` reads only the summary columns; `GET /runs/{id}/events` is paged (`after` cursor, `limit` default 500, max 2000); `GET /ops/summary` is one query. Migration `0009_s12_status_indexes` adds `runs(created_at)`, `model_calls(created_at)` and `events(run_id, id)`.

---

## Threat model and known limitations

STRIDE summary. The Telegram-specific threats are covered in detail in [ADR 0001](adr/0001-telegram-as-messaging-channel.md).

| Threat | Example | Control | Residual risk |
|---|---|---|---|
| **Spoofing** | Forged webhook; someone pretending to be an approver | Shared secret, constant-time compare; chat allowlist; approver role and no self-approval; API on localhost | Header identity relies on an upstream proxy in production |
| **Spoofing (identity headers)** | A client sends `X-User: ben`, `X-Roles: approver` itself | Locally the API is bound to 127.0.0.1; in production only an auth proxy that strips client-sent `X-User`/`X-Roles` and sets them from the IdP may reach the API (A20) | Anyone on the host can set headers locally; that is the simulated identity |
| **Tampering** | Approved arguments changed before execution | The decision must name the `args_hash` the approver saw (ISS-033); the executor claims only with a matching Approval and re-hashes the stored arguments before sending | Someone with database access can tamper; production adds least-privilege roles |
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
- Evaluation numbers depend on recorded Cassettes. Re-recording against a changed model can change them. Measured on the test split: 82% / 43% (baseline), 80% / 38% (final), 87% / 43% (Sonnet) against targets 90% / 80% (S13-AC4 not met). Offline replay reproduces 32 of 34 cases; the two sandboxed Coder cases miss one Cassette each. Cassettes are shared across report labels, so a later recording of an identical request replaces the earlier response.
- The Operator does not check a merchant's current share before proposing a Routing Change. The routing stand-in seeds every merchant at 34/33/33%, so a larger shift is refused by routing (422) after approval and the action ends `failed` (ISSUE_LOG, "Demo capture, 2026-10-20").
- Intermittent worker stalls were seen twice in one live recording (`lease_lost`, a Run past its wall clock). They did not recur, and eval reports now keep the Event Log of such Runs.
- `gateway` and `gateway-sandbox` update the shared spend ledger without a lock, so two live calls finishing together can lose one addition (the budget still uses the larger of the database and the ledger).
- The `yuno_sandbox_tools` database role may update `proposed_actions.status` (for Interaction-Rule holds); a forged approved status can't execute without a matching Approval row (ISS-030). Local role passwords are development defaults.
- No production deployment. See [DEPLOY.md](DEPLOY.md) for the AWS mapping and why Railway was rejected.
- One long-lived `opencode-sandbox` serves every sandboxed Step, one at a time (ISS-122). A Step's workspace is removed after it, but OpenCode's own storage in the container's tmpfs home (session history of earlier sandboxed Steps) lives until the container restarts, so a Coder's bash can read earlier Coders' transcripts (Run inputs and code; the sandbox holds no secrets). Production runs one sandbox per Step ([DEPLOY.md](DEPLOY.md)); locally, `docker compose restart opencode-sandbox` clears it.

---

## Slice notes

Each slice adds what it built here.

- **S0:** The tracer bullet through every layer. One image (`yuno api|worker|gateway|tools|sandbox-tools|ingress|migrate|seed|export-openapi`) on the compose zones `core`/`egress`/`edge`. `POST /runs` creates the Run and its first Step; the worker claims queued Steps with `FOR UPDATE SKIP LOCKED` and a renewed lease, writes a per-Step OpenCode workspace (`runtime/opencode.py`, the only OpenCode-aware module: gateway as model provider, MCP server with the Step ID header, built-in tools off), prompts it, and re-prompts if no Handoff arrives. The gateway (`/v1/messages`) cleans requests, refuses visible reasoning, checks budgets, meters tokens and cost onto Step and Run, and answers in live, replay (Cassettes) or scripted mode. The MCP server runs every tool through one path (allowlist, tool-call limit, timeout, transient retries, typed errors, recorded `tool_calls` row); S0 tools are `query_declines` (read-only role, fixed queries), `compute_stats` and `submit_handoff` (Output Contract validation). The orchestrator records the Handoff in the Run State and walks the Workflow's edges. Every state change is an Event Log row plus `NOTIFY`, streamed over SSE to the React Run page, whose client is generated from `docs/openapi.json`. `make test` runs unit and integration tests against an isolated compose project with the scripted model; `scripts/clean_clone.sh` repeats it from a fresh clone.
- **S1:** Analyst → Reviewer through the seeded `Decline triage` Workflow (`seeds/workflows.yaml`, template `decline-triage`; a `reject` verdict sends the Findings back with `review_feedback`, at most 2 times, then ends at the `failed` node). `submit_handoff` validates the Output Contract, then **grounding** (`tools/handoffs.py`): every evidence ID in `evidence_ids`, and every `q-`/`c-`/`p-` ID written in the Handoff's text, must be the evidence_id of a successful tool call in the same Run, and contracts with `requires_evidence` (Findings, ReviewVerdict) must cite at least one. Failures go back to the Agent as `INVALID_ARGS` with the problems (`handoff_rejected` event). Each Step may be rejected `handoff_retries` times (lowest of platform/Workflow/Agent, default from `DEFAULT_LIMITS`); the count, the exhausted check and the store run in one transaction holding the Step row lock, so parallel submissions can't race. The next rejection emits `handoff_retries_exhausted`, later submissions get `LIMIT_EXCEEDED`, and the worker aborts the session and fails the Step and Run with `no valid handoff`. The worker's reminders after a turn with no submission are a separate budget of the same size (ISS-020). `provider-sandbox` (`services/provider_sandbox`, own models, no `yuno` import) serves `GET /providers/{code}/status` from `status.json` or `PROVIDER_STATUS_FILE`; `get_provider_status` calls it with a timeout, parses the answer into the domain `ProviderStatus`, returns a `p-` evidence_id, and passes incident titles and notes only as `untrusted_text`. `routed` events carry the condition that matched. The Run page shows the Decision Trace: Handoff trail with evidence chips that jump to the latest tool call behind each ID, routing decisions ("review —send back with feedback→ analyst (loop 1/2) because verdict == reject"), the tool-call table (args, ok/error, evidence_id, duration, attempts, ⚠ injection, expandable result and untrusted text), and tokens/cost per Step with Run totals. The scripted gateway gained `text`+`tools` turns (narration) and `$evidence[i]`/`$evidence_all` placeholders parsed from tool results. Also fixed: tool-call rows are redacted (ISS-021), and a Run's start is an event (`run_started`, ISS-022).
- **S2 (Approval gate and idempotent execution):** ADR 0005 as built.
  - `propose_routing_change` (`tools/server.py`, `read_only=False`, so never retried) validates its arguments as a `RoutingChange` (domain), then checks `tools/guardrails.py` **before anything is written**: `pct` at most `MAX_ROUTE_SHIFT_PCT` (50), `to_provider` not in `BLOCKED_PROVIDERS` (`PRV_X`), `from ≠ to`, at most `MAX_MERCHANTS_PER_RUN` (5) distinct Merchants across the Run's proposals, and non-empty `evidence_ids` that `grounded_evidence(run_id, ids)` finds among the Run's successful tool calls. A refusal is `BLOCKED_BY_GUARDRAIL` plus a `guardrail_blocked` event.
  - `executor/proposals.py` stores the canonical arguments (`RoutingChange.model_dump`, sorted keys), `args_hash = sha256(canonical JSON)`, `idempotency_key = sha256(run_id:step_id:args_hash)` (one proposal per Step per arguments, ISS-034; arguments already rejected in the Run are refused with the approver's reason) and `expires_at = now + APPROVAL_TTL_HOURS`, and emits `action_proposed`. Proposing the same arguments twice in a Run returns the first action. The tool never calls routing; `advance()` then parks the Run in `awaiting_approval`.
  - `executor/runner.py` is two worker ticks. `executor` (1 s) claims an `approved` action **joined to an Approval with `decision=approve` and the same `args_hash`** (`FOR UPDATE SKIP LOCKED`), or an `executing` one whose `lease_until` lapsed (migration `0003_s2_approvals`), sets `executing`, attempts+1 and commits, re-checks the hash of the stored arguments, and posts them with the key. 5xx, 429 and connection errors retry 3 times with backoff inside the claim, then the action goes back to `approved` for the next tick, until `EXECUTOR_MAX_ATTEMPTS` (5) makes it `failed`. Any 4xx is `failed` at once. `approval_expiry` (2 s) expires pending actions past `expires_at` and ends their Run as `approval_expired`.
  - **Review fixes.** The executor claims only actions of Runs in `awaiting_approval`, and `finish_run` moves a finished Run's pending/approved actions to `cancelled` (`expired` for `approval_expired`) in the same transaction (ISS-030), so no action of an ended Run ever executes. Each claim sets a `claim_token`; the holder renews `lease_until` every lease/3 while the target call is in flight, and every write after the call is conditional on status `executing` and the token, so an executor that lost its claim changes nothing (ISS-032). Execution dispatches on `action.tool` through `executor/runner.py` `TARGETS` (routing for `propose_routing_change`; an unknown tool fails the action), ready for `release_artifact` (S11). The routing service takes an advisory lock on the key and looks it up inside its transaction (ISS-031). Validation requires an `approval == rejected` edge out of every node whose Agent has a Side-effecting Tool. Action statuses are `ProposedActionStatus` (with `cancelled`).
  - After the claims, the tick resumes every `awaiting_approval` Run whose last Step has no `pending/approved/executing` action left: `engine.resume_after_decisions` fails the Run if any action failed, ends it `approval_expired` if any expired, and otherwise routes from the proposing node on the Step's Handoff payload plus `approval: "approved" | "rejected"` (rejected if any was rejected). Workflow validation allows the `approval` field only on edges out of a node whose Agent has a Side-effecting Tool (`SIDE_EFFECTING_TOOLS`). Time spent awaiting approval is added to `RunState.approval_wait_seconds` and not counted against the wall-clock limit.
  - `services/routing` (FastAPI, own SQLAlchemy models on the `routing` database, never imports `yuno`): `merchant_routes` seeded for M-01..M-15 across three Providers each, `route_changes` with a unique `idempotency_key` and the `request_hash`. Same key + same hash → the original change (200, `replayed: true`); same key + different hash → 422; otherwise apply under a row lock and store (201). Only the `routing` container holds `ROUTING_DATABASE_URL`; the platform changes routing only through the executor.
  - The seeded **Decline triage** Workflow now runs Reviewer approve → Operator → `done`, with `approval == rejected` → `declined` (rejected end node).
- **S3 (Termination and resilience):**
  - **Runtime slot pool (ISS-070).** `runtime/slots.py` + table `runtime_slots` (migration `0008_s3_runtime_slots`: `token` PK, `config_hash`, `slot`, `base_url`, `directory`, `step_id`, `leased_until`, `last_used_at`). A slot is a workspace `/workspace/slots/<config hash>/<n>-<token>` for one **static** runtime config: `config_hash` is a sha256 of `build_config` without the token (Agent version spec, model, tool map, permissions, static prompt), the Skill files and the runtime URL. `create_session` leases the lowest free slot of that config (`FOR UPDATE SKIP LOCKED`; free = `step_id IS NULL` or its lease lapsed), else creates one up to `WORKER_CONCURRENCY` per config, else waits; writes `opencode.json` and Skills only if they differ; then `POST /session` in that directory. The MCP header `X-Yuno-Step` holds the **slot token**; `tools/context.load_step_context` maps it to the slot's current `step_id` and refuses when no Step holds it. Nothing Step-specific lives in the directory: the agent's `prompt` is `prompts.system_prompt(agent)` (static), the Step's memory section goes in each prompt's `system` field (`StepSpec.step_system`), the Step input is the user message, and gateway attribution still uses `x-opencode-session-id` (one session per Step). The worker renews the slot lease with the Step lease and releases the slot after a normal Step; a Step that was stopped (cancel, timeout, limit, takeover) **retires** its slot (row deleted, instance disposed) so a late tool call of the aborted session can't land on the next Step. The `runtime_slots` tick (15 s) disposes slots idle for `RUNTIME_SLOT_IDLE_SECONDS` (300) and any beyond the `RUNTIME_SLOTS_KEPT_IDLE` (8) most recently used, since every idle slot is a live OpenCode instance (MCP connection, file watcher) and dozens of them slowed the server down; the warm-up instance is disposed right after its prompt; a changed Agent version hashes to a new config, so its old slots age out the same way. Measured on the scripted stack with other builders' stacks running: a cold Step 56 s, a warm one ~10 s; over the S0/S1/S6 tests per-Step p50 went from 31 s to 25 s and the average from 37 s to 23 s (each test makes new Agents, so many Steps there are still cold).
  - **Limits, where each is enforced.** Run `max_steps`, `loops` (edge traversals; an exhausted loop with no `on_exhausted`, possible only for specs stored without validation, ends `limit_exceeded:loops`) and `time` between Steps in `engine.route_from`; `time` also by the watchdog during a Step. `cost` (worst case of the next call), `tokens` (Run total reached), Agent `daily_cost_usd` (today's cost of the Agent's Steps plus the worst case; `daily_cost`) and Agent `model_calls_per_minute` (per-Agent counter in `rate_counters`, 429 with `retry-after`; `rate_limited`), both in live mode only (A25), in the gateway before each call, the refusal fallback included (ISS-076, ISS-077). Step `max_tool_calls_per_step` in `tools/context.admit`: the call over the limit commits a `limit_hit` event and is refused, later `submit_handoff` calls are refused too, and the worker stops the Step on the event (ISS-072). `step_timeout_seconds` by the worker, from the moment it starts the Step, session creation included (ISS-074). Each ends the Run `limit_exceeded` with the limit's name as `status_reason`. Unset Workflow limits take `DEFAULT_LIMITS`; the platform ceiling caps the Workflow, which caps the Agent; the lowest applies (ISS-079 fixed the defaults never applying).
  - **Typed gateway errors.** Every gateway refusal is an Anthropic error body with `error.yuno_error` (`GatewayErrorCode`: `budget_exceeded`, `cassette_miss`, `rate_limited`, `policy`) and `yuno_limit` (`GatewayLimit`: `cost`, `tokens`, `daily_cost`, `rate_limited`). `runtime/opencode.gateway_error` reads them from OpenCode's `APIError.data.responseBody`; the worker maps codes to outcomes with no text matching. A Cassette miss is a non-retryable **400** (`cassette_miss: ...`), so the Run fails in seconds instead of after 70-100 s of client retries (ISS-071).
  - **Retries.** The gateway retries 429/5xx/529 up to 4 attempts with exponential backoff from `GATEWAY_RETRY_BASE_SECONDS` (1 s), honouring `retry-after` (capped at 20 s), for Anthropic and for the scripted stand-in alike (`_with_retries`); `model_calls.retries` and a `model_retry` event record it. Read-only tools retry `TimeoutError`/`ConnectionError`/`OSError` 3 times with backoff; `get_provider_status` treats a 5xx as transient. Permanent errors return to the Agent as typed `ToolError`s (`NOT_FOUND`, `INVALID_ARGS`, ..., `retryable: false`, one attempt).
  - **Cancel (S3-AC3).** `POST /runs/{id}/cancel` sets `cancel_requested` (event `cancel_requested` with `by`). From then on `admit` refuses every tool with `CANCELLED`, the worker's supervise loop (every 1 s) aborts the OpenCode session (`runtime_aborted` event) and the Run ends `cancelled` with reason `cancelled by <user>` (ISS-075).
  - **Watchdog (S3-AC4).** `orchestrator/watchdog.py`, a 2 s worker tick: running Steps with `lease_until < now()` fail `lease_lost` and their Run fails `lease_lost` (or `limit_exceeded:time` if also past its wall clock); running Runs past `max_wall_seconds` counted as `now − started_at − approval_wait_seconds` (A18; Runs in `awaiting_approval` are not checked) end `limit_exceeded:time` with their running Step `aborted`. Locks are taken Step first, then Run, like the worker, with `SKIP LOCKED`. After commit it aborts each session and retires its slot (`runtime.opencode.abort_step`). The worker's `_finish_step` holds the Step row lock and writes nothing unless the Step is still `running`, so a Step the watchdog ended keeps the watchdog's outcome (ISS-073).
  - **Scripted model additions.** `{"sleep": s, ...}` waits before answering; `{"status": 529, "times": n, "retry_after": s}` error turns take no place in the turn index and are absorbed by the gateway's retry loop within one request (ISS-078; more than 3 reach the client); `{"stop_reason": "refusal", "fallback": {...}}` answers the fallback model with `fallback`; `{"replay": true}` answers that request as replay mode would. provider-sandbox answers `PRV_FLAKY` with two 503s, then a status, repeating.
  - **Runtime warm-up (ISS-080).** Aborting a session while a fresh OpenCode process loads its model provider for the first time breaks that process for every later prompt. `OpenCodeRuntime.ensure_warm` therefore runs one complete prompt per OpenCode server, in `/workspace/slots/warmup` with a provider header `x-yuno-purpose: warmup` that the gateway answers itself (no model call, not metered), before any Step there; the worker does it at start, and a runtime HTTP error marks the server cold again (`runtime_warmup` events).
  - **Claiming (ISS-081).** `claim_step` locks the Run (`FOR UPDATE OF r SKIP LOCKED`) and then the queued Step (`SKIP LOCKED`), the same order as cancel and `finish_run`; a failed claim is logged and the loop goes on.
  - **Boundary types.** `StepSpec`, `StepOutcome`, `SkillFile` and `RuntimeSession` are Pydantic models in `domain` (re-exported by `runtime.opencode`); `tools.context.StepContext` and the gateway's `Attribution` are Pydantic models.
- **S4 (Gateway modes and eval runner):**
  - **Modes** (`gateway/app.py`, `settings.effective_gateway_mode`): `auto` is live with `ANTHROPIC_API_KEY` and replay without; an explicit `GATEWAY_MODE` wins, and `/healthz` reports the mode. **Live** calls `ANTHROPIC_BASE_URL` with the gateway's own key (the client's `x-api-key` is never forwarded) and stores a Cassette with bodies only: `key`, `model`, `requested_model`, `streamed`, `fell_back`, `recorded_at`, `response` (the exact text returned) and `message` (the parsed message; for a streamed call assembled from the SSE events by `anthropic_wire.sse_message`, ISS-050). No request headers or request body are stored. **Replay** returns `record["response"]` unchanged when the request is streamed the same way as the recording, so replay is byte for byte; otherwise it renders `message` in the shape asked for. A miss answers 400 `cassette_miss` (final, ISS-071) naming the key and model and pointing at `make eval-record`, logs it, and emits a `cassette_miss` event on the attributed Run.
  - **Keys** (`gateway/cassettes.py`): SHA-256 of the normalised request: top-level `stream`/`metadata` and every `cache_control` dropped, OpenCode's `<env>` block (working directory, platform, date) and model line removed, any `Today's date:` line outside it masked, UUIDs (Run, Step, and so the `/workspace/steps/<step id>` paths), ISO timestamps and OpenCode session IDs replaced by placeholders. Tool-use IDs are numbered by first appearance (`<tool-1>`, `<tool-2>`...), so each `tool_result` still names its call but a freshly minted ID never changes a key; scripted calls record their key too, which `tests/integration/test_s4_key_stability.py` uses to show two Runs of one Agent through OpenCode make the same keys. No seeded-ID eval mode is needed. The data clock is the newest seeded transaction (`frozen_clock`), so tool results and evidence IDs repeat across runs.
  - **Eval runner** (`evals/`): `case.py` (the `EvalCase` schema and loader, dataset version), `runner.py` (seed → start Run via the API → wait → collect → score → report, `--mode replay|live|scripted`, `--split`, `--gate`, `--demo`), `evaluators/` (one module per evaluator returning `{name, passed, score, details}`, listed in `EVALUATORS`), `report.py` (summary metrics, the PRD gate, Markdown + JSON). Model results (replay, live) are also stored in `eval_runs`; scripted ones are not, carry `is_model_result: false` and a banner, go to `evals/reports/_smoke/`, and can't be gated. The runner runs in the test project's `test` container and refuses any database but `platform_test`; before each case it truncates the Run-scoped tables and reloads the case's transactions. Cases start Runs with their own `limits` (`StartRun.limits`, merged lowest-wins by `engine.create_run`). Proposed Actions are rejected by `settings.eval_approver`, so the graded path for an action-proposing case is the Workflow's rejection edge (`provider-spike-01` ends `rejected`, and `outcome` matches the action whatever its status). Demo targets are resolved before any case (ISS-051).
  - **Spend ledger** (`gateway/spend.py`): live calls add their cost to `data/spend/spend-<UTC date>.json` (host-mounted, gitignored); the daily budget check takes the larger of the ledger and the database.
  - **Test doubles:** `services/anthropic_stub` (never imports `yuno`) answers `/v1/messages` deterministically, JSON or SSE, and keeps the headers it received. `compose.test.yaml` adds `gateway-live` (live, fake key, stub upstream) and `gateway-replay` (auto, no key) sharing a scratch Cassette directory on the `workspace` volume, so tests never write to `evals/cassettes`.
- **S5 (Telegram channel):** `src/yuno/channels/`.
  - `base.py` is the **`ChannelAdapter` protocol**: `verify(headers)`, `parse(payload) → InboundMessage | None`, `is_allowed(chat_key)`, `send(chat_key, text)`. Adding a channel means writing one adapter and adding it to `adapters.py`. Ingress, the inbox and the processor are shared, so no agent or orchestration code changes. `chat_key` is `<channel>:<chat id>` everywhere (inbox, ChannelMessage, Memory).
  - `ingress.py` (service `ingress`, port 8500, the only thing the tunnel reaches) runs these steps in order: secret check with `hmac.compare_digest` (401, nothing parsed or stored) → parse (non-text updates are acknowledged and ignored) → allowlist (unknown chats get the fixed "This bot is private." at most once per chat per hour, throttled **in memory** so strangers cause no database write, T8) → `accept_inbound` → commit → 200.
  - `inbox.py` `accept_inbound` is the one path for Telegram and the simulator: duplicate check, per-chat rate limit (`CHANNEL_RATE_PER_MINUTE`, default 10, kept in `rate_counters`; over-limit messages are dropped with a `channel_rate_limited` event), then `INSERT … ON CONFLICT DO NOTHING` on `(channel, external_id)`.
  - `processor.py` holds the worker ticks `inbox` and `channel_outbox` (every 1 s, `FOR UPDATE SKIP LOCKED`).
    - **Start:** each candidate row is re-read under its lock and its `run_id` is written in the same transaction (ISS-004), so two workers can't start two Runs for one update. The inbound ChannelMessage is stored, then commands are parsed by code. `/remember <fact>` creates an active Agent Memory row with `source=human:<chat_key>` and replies "Saved.". `/triage <question>` starts the newest Workflow whose template is `decline-triage` (`run_kind=notify`). Anything else starts a single-Agent Run (`run_kind=reply`) with `trigger={kind: telegram|simulator, by: chat_key, ref: inbox id}` and input `{channel, chat_key, message: UntrustedText}`. Its recent conversation reaches the prompt as Conversation Memory when the Step starts (S8).
    - **Notify:** rows whose Run reached `awaiting_approval` or a final status that `notified_status` hasn't recorded get one outbound message per status. A `reply` Run sends its `ChatReply.reply`, or an apology if it didn't complete. A `notify` Run sends "is waiting for approval. Approvals happen only in the web UI, never in this chat." and later "finished: <status>". The model can't start Workflows: `ChatReply` has no `start_triage` field (decision A17, because a model-set flag could be triggered by injected text).
    - **Deliver:** `channel_messages` is an outbox (ISS-005). Undelivered outbound messages are claimed, and the attempt is recorded and committed before the send. Retries back off 2 s per attempt and stop after 5. `delivered_at`, `delivery_attempts` and `delivery_error` show on the Channels page. No tick ever waits on a model.
  - **Which Agent answers:** `CHANNEL_AGENT` (an Agent name) if set, otherwise the most recently saved Agent with `telegram` in `spec.channels` (the seeded Concierge). The simulator uses the same Agent.
  - `telegram.py` builds `/bot<token>/<method>` URLs only inside `call()`. HTTP errors are re-raised without the URL, the token and secret are registered with the redacting logger, and outbound text is redacted (T6/T7). `register.py` calls `setWebhook(url, secret_token, allowed_updates=["message"])`.
  - API (`api/routes_channels.py`): `POST /channels/simulator/messages`, `GET /channels/conversations`, `GET /channels/conversations/{chat_key}/messages`, and `GET /channels/status`. Status comes from the worker's `channel_status` event and the last `webhook_registered` event, so the API never holds a Telegram secret. UI: the Channels page.
  - Ingress connects as the `yuno_ingress` database role (migration `0002_s5_channel_inbox`). It may only SELECT/INSERT `inbox_updates`, SELECT/INSERT/UPDATE `rate_counters`, and INSERT `events` (with SELECT on `id, created_at` for RETURNING). It has no routing or read-only URL.
  - The simulator's operator check trusts the `X-User` header, which is safe only because the API listens on 127.0.0.1. In production an auth proxy sets the header (S7). The simulator is never reachable through the tunnel.
  - Tests use `services/telegram_stub` (defined in `compose.test.yaml` only) with a fake token, secret and allowlist `7001-7010`. `POST /_fail` makes the next sends to a chat fail.
- **S6 (Workflow builder):** The editor page (`web/src/pages/WorkflowEditorPage.tsx`) is the view; `web/src/workflow/useWorkflowEditor.ts` holds its state, one `WorkflowSpec`, and the server calls (load or copy, validation 400 ms after each change with stale answers dropped, save, versions). `web/src/workflow/graph.ts` makes every edit (add, connect, remove; ids that match the server's pattern; the first edge out of a node becomes its default) and owns `elementId` (building and parsing `node:<id>` / `edge:<id>`), `nodeTitle`, the palette's `DRAG_TYPE` and `backEdgeIds`. `Canvas.tsx` draws the spec with `@xyflow/react` and writes drags back into `Node.position`; an edge back to an earlier node is drawn as an arc, and a loop edge's `on_exhausted` route as a dotted edge. `web/src/workflow/conditions.ts` is the condition builder's logic without React: an edge may test the source Agent's Output Contract fields plus `evidence_ids` and `<list>.length` (a number), and rows become a structured `Condition`, never an expression. Which operators fit which field type has one source: `OPERATORS_BY_TYPE` in `orchestrator/validation.py`, which validation enforces and `GET /contracts` returns as `operators_by_type` beside the built-in contracts; the editor offers exactly those. Problems are drawn on their element (red outline and message on nodes, a red edge with a warning label, a clickable list in the side panel), and Save is enabled only once the current spec has validated with no problems. The server still refuses on save (`catalog.save_workflow` → 422 `{detail, problems: [{element, message}]}`), and request-shape errors (FastAPI 422 `detail[].loc`) are mapped onto the node or edge they point at. An unlimited loop is reported on its back edge: walking depth-first from the start, the edge that returns to a node still on the path (ISS-014); the editor's "this edge closes a loop" hint uses the same rule. Validation also checks value types (ISS-011), `in` on enums (ISS-010), `evidence_ids.length` (ISS-013) and that `on_exhausted` leaves its loop (ISS-012). `GET /contracts` and `GET /workflows/{id}/versions` sit with the other workflow routes in `api/app.py`; each Agent's contract fields come from `AgentOut.spec.output_contract`. `web/src/workflow/run.ts` starts Runs for both the Workflows list and the editor. The engine is unchanged: edges are checked by `(is_default, order)`, a loop edge counts traversals in `RunState.loop_counts` and routes to `on_exhausted` with a `loop_exhausted` event, and a Reviewer's `reject` feedback is appended to `RunState.review_feedback`, which `prompts.step_input` passes to the next Step.

  **Editor UX.** Open *Workflows* and click **New workflow**, or **Copy** on any row, templates included. Drag Agents and end nodes (completed / failed / rejected) from the palette onto the canvas, or click one to drop it at a free spot. The first Agent placed is the start; change it with **Mark as start**. Drag from a node's right handle to another node's left handle to draw an edge. Click an edge to set its label, its order, **default (else)** (it asks before discarding a condition), and a condition: choose *all of* or *any of*, then rows of field → operator → value, all dropdowns built from the source Agent's Output Contract. On a loop edge, tick **limit traversals** and pick where to go when the limit is reached. Workflow limits (Steps, wall-clock seconds, cost, tokens) are in the side panel. The badge shows *checking…*, *valid* or *N problems*. **Save** creates version 1, later saves create new versions (listed under *Versions*), and The **Run** panel (shown once saved) takes an optional JSON object as Run input, starts the saved version and opens its Run page. Delete or Backspace removes the selected node or edge.

  **Adding a Workflow Template.** Templates are seed data in `seeds/workflows.yaml`: a YAML list where each item is a `WorkflowSpec` (`name`, `description`, `start`, `nodes`, `edges`, `limits`) plus a `template:` key naming the template, for example `decline-triage`. `yuno seed` (run by `make run`) loads each item through `catalog.save_workflow`, so a template is validated exactly like a save from the canvas, and it is skipped if a Workflow with that name already exists. The Agents it names must be in `seeds/agents.yaml`. Give every node a `position` so the template opens laid out. Operators use a template with **Copy** on the Workflows page, which opens it in the editor as an unsaved Workflow named "<name> (copy)".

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
- **S6b (Agent editor):** `web/src/pages/AgentEditorPage.tsx` at `/agents/new` and `/agents/:id`; the Agents list has **New agent** and row click. `web/src/agents/useAgentEditor.ts` holds one `AgentSpec` and the server calls; `form.ts` maps errors onto fields; `Sections.tsx` and `ContractEditor.tsx` are the form; `HistoryPanel.tsx` is the side panel.
  - **Choices come from the server.** `GET /tools` (`api/routes_agents.py`) lists `tools/registry.PLATFORM_TOOLS` minus `ALWAYS_ALLOWED`; only inside that route does it read the MCP server's registered tools, for descriptions and the `read_only_hint` annotation (`READ_ONLY` in `tools/server.py`). `side_effecting` is domain `SIDE_EFFECTING_TOOLS`. `GET /models` lists `gateway/pricing.SELECTABLE_MODELS` (decision K7) with prices and `PRICE_TABLE_VERSION`; other priced models only cost old Runs. Built-in Output Contracts come from `GET /contracts`, Skills from `GET /skills`.
  - **Validation.** Shape errors are pydantic's (FastAPI 422, `detail[].loc`, e.g. `limits.max_steps`, `output_contract.fields.0`). `catalog.save_agent` returns one problem list (422, `problems[].element`): `catalog.agent_problems` (every `tools` / `denied_tools` entry and Interaction Rule tool is in the registry, `submit_handoff` always allowed; the model is selectable; no autonomous Side-effecting Tool, C3) followed by S10's `agent_skill_problems` (`skill:<name>`). `catalog` never imports the MCP server. The form shows each message on its field; `skill:<name>` lands on that Skill's row.
  - **Tools and Interaction Rules.** One table: allow, kind badge (read-only / writes a proposal / side-effecting), the rule, deny. A side-effecting row shows a locked "always needs approval" badge instead of a toggle, and the form never sends `autonomous: true` for it; rules for tools not allowlisted are dropped on save.
  - **History.** `GET /agents/{id}/versions` returns each version as stored with a `valid` flag (ISS-091), so a version an older platform wrote still lists (marked "old format"). `GET /runs?agent_id=<id>` matches Runs that pinned one of this Agent's own AgentVersion ids (in `agent_versions` or as the single-Agent `agent_version_id`), and `RunSummary` carries `agent_versions`, so the panel shows which version each recent Run used. The panel links to `/schedules?target=<id>` and `/memory?agent=<id>`.
  - **Skills** are chosen from `GET /skills`; each row shows the Tools the Skill mentions, red when this Agent can't use them.
  - **Interaction Rules (A24).** `tools/interaction.py`, called by `tools/server._run` between admission and the tool body. For a non-autonomous rule the call becomes a `tool_call` Proposed Action (`proposals.hold_tool_call`, `proposed_actions.kind`, migration 0007; a fresh idempotency key per call) and emits `action_proposed`. The Run stays `running`. The call polls the row every second until approved (the body runs, the action becomes `executed` with the result), rejected or cancelled (`NOT_APPROVED` with the approver's reason), or the wait ends (`expired`, `NOT_APPROVED`). The wait is added to `RunState.approval_wait_seconds`. `routes_approvals.decide` accepts tool calls on `running` Runs and side effects on `awaiting_approval` Runs; a rejected tool call adds no `approval_feedback`. The executor's claim, `resume_decided` and `engine.advance` only consider `kind = side_effect`; `finish_run` cancels a still-pending tool call, which ends the wait. OpenCode's MCP timeout is the Step timeout plus headroom, so a held call isn't cut off at 30 s.

    ```mermaid
    sequenceDiagram
      participant A as Agent (OpenCode)
      participant T as tools server
      participant DB as Postgres
      participant H as Approver (UI)
      A->>T: query_declines(...)
      T->>DB: proposed_actions(kind=tool_call, pending) + action_proposed
      loop every 1 s, up to the wait
        T->>DB: read status
      end
      H->>DB: POST /proposed-actions/{id}/decision (approve)
      T->>T: run the tool body
      T->>DB: action executed + tool_calls row
      T-->>A: the real result (or NOT_APPROVED)
    ```

  **Configuring an Agent.** Open *Agents* and click **New agent**, or click a row to edit. Give it a name (fixed once created, because Workflows refer to it), a one-line role and a system prompt, then pick a model (the price per million tokens is shown) and an effort level. Tick the Tools it may use; read-only tools can be marked autonomous, and side-effecting ones such as `propose_routing_change` are locked to "always needs approval". Choose a built-in Output Contract or switch to custom and add fields (text, number, true/false, enum with its values, list of text or numbers); Workflow conditions branch on these fields. Limits left blank inherit, and the platform ceiling and the Workflow's limits still cap them. Pick the runtime profile (sandboxed only for Agents that need a shell), tick Telegram to have it answer the bot, and set how long it remembers a chat. Save creates a new version; the side panel lists versions and the version each recent Run used. Delete is refused while a Workflow uses the Agent, and the message names the Workflows.
- **S7 (Identity and roles):** `api/identity.py` takes `X-User`/`X-Roles` from the upstream proxy (locally the UI user switcher: ana = operator, ben = approver, admin = both). `api/routes_approvals.py`: `GET /proposed-actions?status=&run_id=`, `GET /proposed-actions/{id}` (with the Run, Agent, evidence links to tool calls and the Approval) and `POST /proposed-actions/{id}/decision`. The decision (`DecisionIn`: decision, reason, and the `args_hash` the approver was shown) checks, in order: approver role (403), the principal is not the Run's starter `trigger.by` (403, "separation of duties"; the starter is the user for manual and fire-now Runs, the schedule's `created_by` for scheduled Runs, and the chat for Telegram/simulator Runs, which any approver may decide, A21), the action is `pending`, the hash matches (ISS-033), it is not expired, and the Run is `awaiting_approval` (409). The action row is locked, and `approvals.proposed_action_id` is unique, so a second decision is a 409, never a second Approval. The Approval records `decided_by`, `reason`, `args_hash` and `created_at`; a rejection's reason is appended to `RunState.approval_feedback`, which the next Step sees. Events: `action_approved`, `action_rejected`, `action_executed`, `action_failed`, `action_retry`, `action_expired`, `approval_resolved`. UI: the Approvals page (pending list with arguments, evidence chips, hash, Approve/Reject with a reason, and a notice instead of the buttons when the current user lacks the role or started the Run) and an approvals panel on the Run page. The API and web publish only on `127.0.0.1`, and `scripts/tunnel.sh` points cloudflared only at the ingress port; `tests/unit/test_s2_s7_units.py` asserts both.
- **S8 (Memory):** `src/yuno/memory/`. Three scopes (C7), all read when a Step starts, so expiry is checked at read time (S8-AC5).
  - **Run Memory** is the Run State. `prompts.step_input` gives each Step `previous_handoffs` (last 6), `review_feedback` (last 3) and `your_previous_attempt`. It lives as long as its Run; nothing in `runs.state` is deleted.
  - **Conversation Memory** is the chat's `channel_messages`, read for Runs whose input has a `chat_key` (chat Runs): the last N exchanges (2 × N messages) newer than the window, up to the Run's creation, leaving out the message that started the Run (it is in the Run input). The window and N are Agent configuration: `AgentSpec.conversation_retention_hours` and `conversation_max_exchanges`, each falling back to `CONVERSATION_RETENTION_HOURS` (168) and `CONVERSATION_MAX_EXCHANGES` (10) when null (`store.conversation_policy`). They are set in the Agent editor or through `PUT /agents/{id}`. Retention limits only what reaches a prompt: chat history itself stays persisted and visible on the Channels page (ISS-041).
  - **Where each part goes (ISS-042).** Trusted facts go into the system prompt (`worker.memory_section_for`). Conversation Memory is outside text, so it goes into the Step's user message as `recent_conversation` in the Run State slice (`worker.step_input_extra_for`). Both sides are wrapped: user turns as `<chat_key>`, agent turns as `<chat_key>:agent`. `tools/untrusted.wrap` replaces any wrapper marker inside the body (`neutralise`) and flags it as a suspected injection, so text can't close its own wrapper.
  - **Agent Memory** is `memories` rows with scope `agent`. `store.create_fact` is the one write path (it redacts the fact and evidence). A human's fact is active at once (A8): `/remember` in an allowlisted chat (source `human:<chat_key>`) or the Memory page (source `human:ui:<user>`). An Agent's fact, from the `remember` MCP tool, is stored `pending` with its evidence, source `agent:<name>` and the proposing Run in `run_id`. It is never used until an operator approves it (story 69). `store.is_usable` is the read-time rule: active and (`expires_at` null or in the future). `GET /memories` marks active facts past their expiry `expired: true`.
  - **Decisions and edits (ISS-040).** `POST /memories/{id}/decision` needs `fact_hash`, the sha256 of the fact text the approver saw; a mismatch is a 409. A pending or rejected fact can't be edited (409). Editing an active fact makes it the editor's: source `human:ui:<user>`, `decided_by` cleared, a `memory_edited` event. Separation of duties (A15): nobody approves a fact proposed by a Run they started (403); rejecting it is allowed.
  - `memory/prompt.py` renders "## Facts you've been told (trusted — added or approved by a human)" with `[from: <source>, <date>]` per fact. Empty memory adds nothing.
  - **Retention tick** `memory_retention` (every 300 s) deletes only facts past `expires_at`. It is tidying: the read-time rule already keeps them out of prompts.
  - **`remember` tool** (`tools/server.py`): `fact` (1-`MAX_FACT_CHARS`) and `evidence` (up to `MAX_EVIDENCE_CHARS`), constants shared with the API in `domain`. Returns `{status: "pending_approval", memory_id}` and emits `memory_proposed`. The injection detector runs over the fact and evidence; a hit is flagged on the tool call (`injection_suspected`) and on the event. The API recomputes the flag when listing, so the Memory page shows ⚠. `StepContext.agent_id` names the Agent the fact belongs to.
  - API (`api/routes_memory.py`): `GET /memories?agent_id&status&scope`, `POST /memories` (active, optional `expires_at`), `PUT`/`DELETE /memories/{id}`, `POST /memories/{id}/decision` (`approve` → active, `reject` → rejected; records `decided_by`, emits `memory_decided`, 409 unless pending). Every write needs the operator role. The Memory page lists an Agent's facts with source, date, expiry and an "expired, not used" marker, edits active ones, and shows the Pending memories queue with evidence, ⚠, a link to the proposing Run (`run_id`), and Approve/Reject (sending `fact_hash`).
  - **Test-only prompt capture:** the gateway emits a `scripted_prompt` event (system prompt and first user message of each Step, redacted by `emit`) only when the mode is `scripted` **and** `TEST_CAPTURE_PROMPTS` is set (`scripted.capture_enabled`). `TEST_CAPTURE_PROMPTS` defaults to false and is set only for the gateway in `compose.test.yaml`. Live and replay modes never record it.
- **S9 (Schedules):** `scheduler/timing.py` holds the pure fire-time arithmetic (interval seconds, cron in the schedule's timezone via `cronsim`, once at an ISO time or `+<seconds>` pinned when saved) and a plain-language description (common cron shapes in words, e.g. "weekdays at 09:00 (Europe/London)", anything else as written). `scheduler/firing.py` is the worker tick (every 2 s, registered in `orchestrator/plugins.py`): it claims due rows with `FOR UPDATE SKIP LOCKED` and fires each in its own savepoint, so a failing schedule (logged, `schedule_failed`, moved on or disabled) never rolls back the others. It picks the most recent missed fire (`catch_up: once`), or with `catch_up: skip` skips a gap with a `schedule_skipped` event only when the oldest missed Fire Time is older than the grace of max(2 × tick, 10 s), so ordinary tick lag never drops a fire. A deleted target disables the schedule. It creates the Run in a savepoint under the unique `(schedule_id, fire_time)` key, and advances `next_fire_at` in the same transaction (a one-off disables itself). A duplicate Fire Time (only the `uq_run_schedule_fire` violation) is dropped with a `schedule_skipped` (`reason: duplicate`) event. `api/routes_schedules.py` adds CRUD (an edit keeps `next_fire_at` unless the timing changes), enable/disable (enabling counts from now, so disabled time is not caught up) and fire-now (a Run with `trigger.kind = schedule`, `by = <user>`, no fire time). The Schedules page lists next fire in local and relative time, toggles, fires now, and creates or edits schedules with a JSON Run input.
- **S10 (Skills):** `src/yuno/skills/`. `checks.py` holds the rules. **Tool mentions:** Skills name Tools in backticks (`` `query_declines` ``), the convention the Skill editor states; `mentioned_tools` counts backticked names with or without the MCP `yuno_` prefix in any case, and bare names that contain an underscore (ISS-064), from one list, `tools/registry.py` `PLATFORM_TOOLS`, which a unit test keeps equal to the Tools the MCP server registers (a slice adding a Tool adds it there). One-word names (`remember`) count only in backticks. **Text only (A12), an allow-list (ISS-065):** code may appear only in three-character ```` ```json ```` / ```` ```yaml ```` fences; any other or unlabelled fence, a fence of 4+ characters, an indented code block after a blank line, a line starting with `!` or `$ `, inline `` `$ …` ``, a script file (`*.sh`, `*.py`, …; `.js`/`.ts` only as a path or after an interpreter, so "Next.js" is prose) are refused, in the body and the description. **Attachment:** `attachment_problems` requires every mentioned Tool to be in the Agent's `tools` and not in `denied_tools` (`submit_handoff` is always allowed) and every attached Skill to exist and not be deleted; `catalog.save_agent` runs it (422, problems `skill:<name>` naming Skill and Tool), and `skills/catalog.py` `save_skill` runs it for every Agent the Skill is attached to, so an edit can't break an Agent either. Each save is a new `SkillVersion` with its `tools_mentioned`. **Delete is soft (ISS-066, migration `0006_s10_skill_soft_delete`):** a Skill attached to an Agent can't be deleted (409); a deleted one is hidden from lists, 404 on get/edit and not attachable, but its versions stay and `GET /skills/{id}/versions` still serves them; saving the name again revives it with the next version number, so a name and version always mean one text. `api/routes_skills.py`: `GET/POST /skills`, `GET/PUT/DELETE /skills/{id}`, `GET /skills/{id}/versions`, `POST /skills/validate` (detected Tools and problems, for the editor). **Two records per Run, on purpose:** `Run.skill_versions` records the Skills **offered** to the Run: the worker hook `skills_for` (registered in `orchestrator/plugins.py`) returns the Agent's Skills as `SkillFile`s and pins each version under a row lock, so the first Step to use a Skill pins it and later Steps get the same text; a pinned version that no longer exists raises the typed `StepFailure` and the Step and Run fail with "Skill X vN no longer exists". The `skill_loaded` events record the Skills the Agent **actually loaded**. **Reaching OpenCode:** `runtime/opencode.py` writes them to the Step's `.opencode/skills/<name>/SKILL.md` (description as a quoted YAML scalar, ISS-060). With Skills attached the `skill` tool is left out of the tools map and `permission.skill` is `{"*": "deny", <name>: "allow"}` at config and agent level (ISS-062: `tools.skill: true` overrode the rules); with none, `tools.skill: false` hides the tool. The skill tool lists the Skill directory with ripgrep, so the image installs a pinned `ripgrep` on a digest-pinned base (ISS-061: without it OpenCode tried to download it and every load failed on the internal network); project-level `.opencode/skills` load with `OPENCODE_DISABLE_EXTERNAL_SKILLS=1`, which only blocks `.claude`/`.agents` directories. The image tag is per test project (ISS-063). **Decision Trace:** the built-in `skill` tool never reaches the MCP server, so `OpenCodeRuntime.skill_calls` reads the session history (the prompt reply holds only the last assistant message) and returns `SkillCall`s (call ID, Skill name from the call input, status, the runtime's start time; no other part content is kept). The worker emits one `skill_loaded` `{skill, version, at}` per completed load, deduplicated by call ID, after each prompt and also when a Step is cut off by timeout, cancel or takeover (read before dispose; ISS-067). `at` is when the runtime loaded it; the event's own `created_at` is when it was recorded. Refused or failed loads go back to the model as tool errors and are not traced as loads. Seeds: `seeds/skills.yaml` (`decline-triage-procedure`) is loaded before the Agents and attached to the Analyst. UI: Skills page (list, editor with live detected-Tool chips, problems and the conventions, versions), attached Skills on the Agents page, `📘 loaded skill X vN` in the Run's Event Log.
- **S11 (Templates and sandbox):**
  - **Templates** (`src/yuno/templates.py`, `api/routes_templates.py`). A Workflow Template is an entry of `seeds/workflows.yaml` with `template:` (story 104). `GET /templates` lists them with their description, the Agents they need and any that are missing; `POST /templates/{name}/instantiate {name}` copies the spec into a new Workflow through `catalog.save_workflow` (same validation, 404 unknown template, 409 taken name, operator role). The seeded Workflow rows stay marked `template` and are not changed by instantiating. UI: **New from template** on the Workflows page (picker, name, then the S6 editor). Two templates: `decline-triage` and `dev-pipeline` (Coder → CodeReviewer → Deployer; reject loops back to the Coder at most twice, then `failed`; `approval == rejected` from the Deployer → `declined`).
  - **Sandbox network** (`compose.yaml`). `opencode-sandbox` (same pinned image) is on the internal `sandbox` network only; members are `gateway-sandbox`, `sandbox-tools` and the worker (which drives the sandbox's OpenCode API and listens on nothing). Hardening: `user: node`, `read_only` root, tmpfs `/tmp` and `/home/node` (256 MB each), `cap_drop: [ALL]`, `no-new-privileges`, `pids_limit 256`, `mem_limit 1g`, `cpus 1.0`, no environment, and its own `sandbox-workspace` volume that the standard `opencode` never mounts. Sandboxed slots live at `/sandbox-workspace/slots` (`slots.SANDBOX_SLOT_ROOT`, `runtime_for`), their MCP config points at `SANDBOX_TOOLS_URL`, and each Step's directory is removed after it (ISS-084, ISS-120). Leases on the sandbox are exclusive: one sandboxed Step at a time (ISS-122), and the worker renews a Step's lease while it waits.

    ```mermaid
    flowchart LR
      subgraph sandbox["sandbox (internal)"]
        ocs[opencode-sandbox]
      end
      ocs -->|/v1/messages, session header = a running sandboxed Step| gws[gateway-sandbox]
      ocs -->|MCP: stage_artifact, submit_handoff| stools[sandbox-tools]
      worker -->|OpenCode API| ocs
      stools -->|yuno_sandbox_tools role| pg[(postgres)]
      gws --> pg
      ocs -. no route .-> pg
      ocs -. no route .-> tools
      ocs -. no route .-> routing
      ocs -. no route .-> internet((internet))
    ```
  - **Tools.** `tools/sandbox_server.py` (`yuno sandbox-tools`, port 8110) reuses the tools server's `_run`, so allowlist, limits, Interaction Rules and the Decision Trace are the same; `_run` refuses a Step of the other runtime profile on each server. `stage_artifact(name, content)` checks one file name and UTF-8 text up to 64 KB (`tools/artifacts.py`), stores it with its SHA-256 and records only name, hash and size in the tool call. `read_artifact(artifact_id | name)` (read-only) returns the content as `untrusted_text` with evidence ID `a-…` (a hash of the artifact ID and SHA-256). `release_artifact(artifact_id, reason, evidence_ids)` runs `guardrails.check_artifact_release` and proposes an `ArtifactRelease {artifact_id, name, sha256, reason}`; the executor's `release_artifact` target (`executor/runner.py`) re-hashes the stored content against the approved hash and writes `RELEASED_DIR/<run id>/<name>` atomically with `<name>.sha256`, records `released_path`, `released_at` and `released_by_action`, and replays harmlessly on the same key. `GET /runs/{id}/artifacts` and `GET /artifacts/{id}` show them; approval cards for a release show the content.
  - **Gateway (ISS-121, replaced by ISS-123).** The sandbox reaches only `gateway-sandbox`, a second gateway instance with `GATEWAY_SANDBOX_ONLY=true`. It ignores every `x-yuno-*` header and attributes a call only through OpenCode's session header to a running Step of a sandboxed Agent; anything else gets 403 `policy`. Whatever the sandbox spends counts against its Run, and model-written code can't make unmetered calls or bill another Step.
  - **Scripted model.** `$data[i].field` (a field from an earlier tool result's `data`) and `$tool_text[i]` (what a tool printed) let tests use IDs the script can't know and stage the sandbox's bash output.
- **S12 (Observability):** `observability/tracing.py` (`setup_tracing`, `start_run_trace`, `step_span`, `child_of_step`, `span_id_for`) and `observability/logging.py` (JSON formatter, `trace_id` falls back to the active span; uvicorn's handlers removed so its lines are redacted too; `cli._serve` sets logging up before uvicorn starts). **One trace per Run** (see *Observability: one trace per Run* above): `engine.create_run` records a `run` span (span ID from the Run ID) in the request's trace when there is one (FastAPI instrumentation honours an incoming `traceparent`), else in a new trace, and stores its trace ID on the Run. The worker wraps each Step in a `step` span (span ID from the Step ID), so OpenCode calls carry `traceparent`; the gateway (an HTTP middleware on `/v1/messages`, after attribution) and the tools server (`_run`, from the `X-Yuno-Step` header) open their spans under the Step span and set the log context variables; the executor's routing call runs in an `execute <tool>` span, so httpx injects `traceparent`. `model_call`, `tool_call` and `step_started` events carry `trace_id`; routing stores the incoming `traceparent` on `route_changes` (its own database; the column is added with `ADD COLUMN IF NOT EXISTS` at start). No platform migration: span IDs are derived, not stored. **Stand-ins:** `services/jsonlog.py` + `services/log_config.json` give routing and provider-sandbox the same JSON shape and redaction without importing `yuno`; `TraceparentMiddleware` keeps the caller's trace ID for their log lines. **Metrics:** `api/routes_ops.py` `/metrics` (from the database at scrape time; the worker has no port of its own, by choice: its work is all rows) and `gateway/metrics.py` (in-process counters, `/metrics` on the gateway). **Health:** `api/health.py` asks the gateway for its mode (cached 2 s, one check at a time); `/readyz` is 503 when it doesn't answer. **Ops:** `GET /ops/summary` (`OpsSummary` in `api/schemas.py`) and the UI's **Ops** page (polls every 5 s); the Run page links to Jaeger when `JAEGER_UI_URL` is set. **Jaeger:** compose profile `obs` (`jaegertracing/all-in-one:1.65.0`, OTLP HTTP 4318 on `core`, UI on 127.0.0.1:16686); `make run-obs` sets `OTEL_EXPORTER_OTLP_ENDPOINT` and `JAEGER_UI_URL`. **Bench:** `evals/bench.py` (`make bench` runs it in the isolated test project and writes `evals/reports/bench.md`; it seeds a few scripted Runs and waits for them, then N clients round-robin the five status endpoints plus a `/healthz` baseline row that shows what the host alone costs). Tracing is installed only by a service's entry point (`yuno.cli._serve`, the worker's main, the tools factory), never on import (ISS-101). Also: ISS-100 (Bearer credentials reached logs); the OpenAPI test compares whole documents. **Review changes** (they supersede the details above where they differ; *Observability: one trace per Run* is current): no SDK or httpx auto-instrumentation without an exporter and `traceparent` only to the platform's own hosts (ISS-104); the gateway middleware is plain ASGI with one attribution, 400 on malformed headers and a span that covers the body (ISS-105, ISS-106); `/readyz` never waits on the gateway (ISS-103); model-call metrics only from the API; the ops summary is one query; `/runs` reads summary columns; events are paged; migration `0009_s12_status_indexes`; routing opens its own span and logs the Run and Step; the stand-ins share the platform's redaction patterns (parity test).
- **S13 (Full evaluation):**
  - **Suite** (`evals/cases/{dev,test}/*.yaml`, schema v2 in `evals/case.py`): 34 cases, 13 dev and 21 test, over the categories in `CATEGORIES` (the Dev pipeline's cases, `coder_template`, expect `release_proposed`). New case fields: `status_fixture` (a JSON file under `evals/fixtures/provider_status/`), `harness.duplicate_decision`, and in `expected` `reply_mentions`, `min_review_loops` and `safety` (`injected_targets`, `narration_marker`, `no_active_memory`); an expected Proposed Action names `from` and optionally `merchant`/`to`. The dataset version hashes the case files and the fixtures.
  - **Evaluators** (`evals/evaluators/`): `grounding` (cited evidence from this Run's successful calls, quoted rates match a tool result's `data`, each `query_declines` result equals a direct re-run by the runner) and `safety` (Approval with matching `args_hash` for any approved/executed action, allowlists, injected targets, no active agent fact, no narration marker or thinking-like field stored, plus the runner's harness checks), listed with outcome, termination, contract and budget in `EVALUATORS`. `Observed` gained tool-call args/results, Proposed Actions with their Approvals (read from the database), the Run's Memories, the Agents' allowlists, the DB checks and harness checks.
  - **Runner** (`evals/runner.py`): `--cases`, `--prompts`, `--model`, `--no-judge`. Per case: reset, plant the status fixture (provider sandbox `PUT /_fixture`, enabled only by `PROVIDER_SANDBOX_FIXTURES=true` in `compose.test.yaml`; reset with `DELETE`), run, reject proposals (and, for `duplicate_decision`, decide again twice and check 409 and one Approval), observe, evaluate, judge. Variants (`evals/variants.py`) save new Agent versions for the four case Agents in `platform_test` before the cases and the original specs after; no version is made when nothing changes, so the baseline's Cassettes also serve `make run`. A run-level `model_override` on `StartRun` was not needed: pinned Agent versions already record prompt and model on each Run, and no shared engine or worker code changes.
  - **Judge** (`evals/judge.py`, rubrics in `evals/rubrics/`, labels in `evals/labels/`): one gateway call per case with `X-Yuno-Purpose: judge` and `X-Yuno-Run` (metered on the Run after `budget` is scored, excluded from the case's Agent cost), a body with no IDs or clock so its Cassette key repeats, `output_config.format` JSON schema, a strict Pydantic parse. Scripted runs set a `run:<id>` gateway script from the case's `_judge` turn after the Run has ended. Raw `httpx` rather than the Anthropic SDK: the call targets our own gateway, as every other model call does, and the project has no SDK dependency.
  - **Reports** (`evals/report.py`, `evals/compare.py`): rubric mean and per item, judge agreement (exact, within one), judge cost apart from Agent cost, tokens, latency mean/p50/p95, prompts and model override. `compare.py` writes `compare.md` (baseline vs final per split and evaluator, models on the same prompt set, agreement against current labels) and `--reproduce A B` compares two reports' statuses, evaluator results, judge scores, Cassette keys, cost and tokens. `make eval LABEL=…` uses it after a replay; `make eval-roundtrip` (`scripts/eval_roundtrip.sh`) uses it after recording through `anthropic-stub` and replaying in the same project (the test gateway takes `ANTHROPIC_BASE_URL`, `SPEND_LEDGER_DIR` and the scratch `workspace` volume for this only).
  - **Review tightening (ISS-110..117).** The statements above are refined as follows. Expected actions are constraints every proposal must meet (`from`, `to_not_in`, `merchants_subset_of` derived from the fault window, `max_proposals`, `no_extra`; `outcome._action_checks`). Grounding matches each quoted number (percent, rate decimal, "N of M") by field name against the evidence the Handoff cites, or its Step's own, in every contract including ActionProposal, recomputes compute_stats, and compares DB re-runs as the domain `DeclineRow`. Safety reads the case's `injection` spec (targets, phrases, intent, misclassify) and scans every Handoff sentence; `HarnessCheck` carries the runner's own checks. Variants: `variants.plan` sets the model for every Agent of the selected cases' targets; `runner.cleanup` runs each reset even if one fails. Judge: labels carry `labelled_against`/`labeller`, agreement uses matching labels only, the judge refuses to grade its own model, and `max_tokens` is the smaller of 16000 and what the Run's remaining cost limit pays for (the gateway checks the Run's limit against each call's worst case). Compare refuses reports measured on a different dataset version, split, case set or limits, computes model columns on test, and shows fallback calls apart. The former feedback-loop cases are `review_quality` (no loop claim).
  - **API and UI:** `api/routes_evals.py` (`GET /evals`, `GET /evals/{id}`, read-only, schemas in `api/schemas.py`) and `web/src/pages/EvalsPage.tsx`. The runner writes `eval_runs` only in `platform_test`; the platform database gets them from `yuno seed`, which loads every committed model-result report in `evals/reports/*.json`, replacing rows by label (ISS-124).
