# Yuno Agent Orchestration Platform

A platform for configuring AI Agents, wiring them into Workflows, running them with limits and a live Decision
Trace, and letting humans approve every side effect before the platform carries it out. It ships with two Workflow
Templates: decline-spike triage for payments operations, and a development pipeline whose Coder runs model-written
code in a network-isolated sandbox.

- Product spec: [docs/PRD.md](docs/PRD.md). Vocabulary: [GLOSSARY.md](GLOSSARY.md).
- Design: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md), [docs/DECISIONS.md](docs/DECISIONS.md), [docs/adr/](docs/adr/).
- Operations: [docs/RUNBOOK.md](docs/RUNBOOK.md). Production mapping: [docs/DEPLOY.md](docs/DEPLOY.md).
- Walkthrough video script: [docs/VIDEO_SCRIPT.md](docs/VIDEO_SCRIPT.md).
- Contributor rules (coding standards, testing, bug-fix protocol): [AGENTS.md](AGENTS.md).

## Setup

You need Docker (with Compose v2) and `make`. Nothing else runs on the host, except `cloudflared` if you connect a
real Telegram bot with `make tunnel`.

```bash
make run        # creates .env from .env.example, builds and starts everything, waits until ready
```

- UI: http://127.0.0.1:8780 · API docs: http://127.0.0.1:8700/docs
- `make test` runs the unit and integration tests in an isolated compose project with the scripted model;
  `make eval` scores the Agents offline from the committed Cassettes. `make help` lists every target.
- Known gap: the offline replay reproduces 32 of the 34 Eval Cases. The two sandboxed Coder cases miss one
  Cassette each, so `make eval` (and therefore `make clean-clone`) exits 3 today; see
  [docs/ISSUE_LOG.md](docs/ISSUE_LOG.md), "Replay of the 2026-10-19 baseline".

## Configuration

All configuration is environment variables read by `src/yuno/settings.py`; `.env.example` names them. Compose
passes each service only the variables it needs, so secrets reach only their owners.

| Variable | What it does |
|---|---|
| `ANTHROPIC_API_KEY` | Live model calls through the gateway. Without it the platform runs offline (replay). |
| `GATEWAY_MODE` | `auto` (live with a key, else replay), `live`, `replay` or `scripted` (tests). |
| `DAILY_BUDGET_USD` | The platform's live spend per UTC day. |
| `TELEGRAM_BOT_TOKEN`, `TELEGRAM_WEBHOOK_SECRET`, `TELEGRAM_ALLOWED_CHAT_IDS`, `PUBLIC_WEBHOOK_URL` | The Telegram channel. Leave empty to use the channel simulator. |
| `APPROVAL_TTL_HOURS`, `MAX_ROUTE_SHIFT_PCT`, `BLOCKED_PROVIDERS`, `MAX_MERCHANTS_PER_RUN` | Approval expiry (24) and Routing Change guardrails (50, `PRV_X`, 5). |
| `EXECUTOR_MAX_ATTEMPTS` | Attempts before an approved action is `failed` (5). |
| `API_PORT`, `WEB_PORT`, `INGRESS_PORT`, `JAEGER_PORT` | Host ports (8700, 8780, 8500, 16686). |
| `CHANNEL_AGENT`, `CHANNEL_RATE_PER_MINUTE` | The Agent that answers chats (default: the latest Agent with `telegram` in its channels) and the per-chat rate limit (10). |
| `CONVERSATION_RETENTION_HOURS`, `CONVERSATION_MAX_EXCHANGES` | Chat history an Agent sees (168 hours, 10 exchanges). |

Other limits (platform ceilings, lease and slot timings, the judge model) are code defaults in
`src/yuno/settings.py`. Compose does not pass them through, so change them there or add them to the service's
`environment` in `compose.yaml`.

## Demo

Without `ANTHROPIC_API_KEY` the gateway replays recorded Cassettes, and only two demo targets are recorded: the
Decline triage Workflow with its default input `{}` and the Probe Agent. The other steps below need a key; in
replay they fail fast with `cassette_miss`.

1. `make run`, open the UI, and pick the user `ana` (Operator) in the user switcher.
2. **Workflows → New from template → Decline triage.** Run it: the Analyst finds the planted PRV_B decline spike,
   the Reviewer checks it against the evidence, and the Operator proposes a Routing Change.
3. Switch to `ben` (Approver), open **Approvals**, read the evidence and approve. The executor carries out exactly
   the approved arguments with an idempotency key; the Run view shows the whole Decision Trace live. Known
   limitation: the routing stand-in seeds each merchant at 34/33/33%, and the Operator does not check a merchant's
   current share, so a proposed shift larger than that share is refused by routing (422) and the action ends
   `failed`. Approve a shift no larger than the merchant's share (about 33 points) to see it executed.
4. **Workflows → New from template → Dev pipeline.** The Coder writes and tests code in `opencode-sandbox`, which
   can reach only the model gateway and its own tool server; it stages the file, the CodeReviewer reads and
   approves it, and the Deployer proposes its release. Only after `ben` approves does the platform write the file
   to `data/released/<run id>/`, with its SHA-256 next to it. The platform never executes it.
5. **A handled failure.** In **Runs**, cancel a running Run (it ends `cancelled by ana` within a second), or set
   the Workflow's **Max Steps** to 1 in the builder's Limits panel and run it again: it ends `limit_exceeded:steps`, and
   the Run page and **Ops → Recent terminations** show which limit stopped it.
6. **Chat.** **Channels** has a simulator that goes through the same verified inbox as Telegram. With a bot
   configured, `make tunnel` connects it (see [docs/RUNBOOK.md](docs/RUNBOOK.md)); then message the bot:
   - a question ("how is PRV_B doing?") gets an answer with real numbers from the Concierge Agent;
   - `/remember <fact>` saves an active fact to the Concierge's Agent Memory (**Memory**, pick Concierge);
   - `/triage <question>` starts the Decline triage Workflow; the chat is told when it needs approval or finishes.
7. **Schedules.** **Schedules → New** runs an Agent or Workflow on a cron expression or once at a time;
   **Fire now** starts it immediately.
8. **Traces and evals.** Every Run page shows its Decision Trace, tool calls, tokens and cost, the Agent,
   Workflow and Skill versions it pinned, and its trace ID (`make run-obs` adds Jaeger). **Runs** filters by
   status, Workflow and trigger. **Ops** shows today's live spend against `DAILY_BUDGET_USD`, counted the way the
   budget counts it (eval recordings included). **Evals** lists the committed evaluation reports, loaded on start.

## Evaluation

`make eval` replays the committed Cassettes offline and scores every Eval Case (`evals/cases/{dev,test}`) with
six deterministic evaluators (outcome, termination, contract, grounding, safety, budget) and an Opus 5.5 rubric
judge. Reports are in `evals/reports/` (baseline, final and the model comparison in `compare.md`). Recording
needs a key: `make eval-record`, step by step in [docs/RUNBOOK.md](docs/RUNBOOK.md). The design and the
requirement → test matrix are in [docs/TEST_PLAN.md](docs/TEST_PLAN.md).

Measured live on the 21-case test split (deterministic pass rate / end-to-end success, targets 90% / 80%):
baseline prompts on Haiku 5.5 **82% / 43%**, tuned prompts **80% / 38%** (they gained only on the dev split),
Sonnet 5.5 **87% / 43%** at about ten times the cost per completed task. The targets are not met.
Judge agreement with blind human labels, within one point: 64% (baseline), 95% (final), 62% (Sonnet). Details:
[evals/reports/compare.md](evals/reports/compare.md).

## API

The OpenAPI contract is [docs/openapi.json](docs/openapi.json), browsable at http://127.0.0.1:8700/docs while the
platform runs. `make openapi` re-exports it and regenerates the web client.

## Known limitations

Listed with the threat model at the end of [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md#threat-model-and-known-limitations).
How AI was used to build it: [docs/AI_USAGE.md](docs/AI_USAGE.md) and [docs/AI_LOG.md](docs/AI_LOG.md).

## Architecture

One Python package (`src/yuno`) with a start command per service (`api`, `worker`, `gateway`, `tools`,
`sandbox-tools`, `ingress`), two OpenCode runtimes (`opencode` and the isolated `opencode-sandbox`), Postgres, and a
React UI in `web/`. Agents only propose: Handoffs are validated against Output Contracts, side effects become
Proposed Actions, and the executor runs them after an Approval. Network zones, sequences, the data model and the
threat model are in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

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

- **Why OpenCode** ([ADR 0002](docs/adr/0002-opencode-runtime-with-platform-owned-orchestration.md)): its HTTP
  server takes a per-call system prompt, model and tools, has native MCP and per-agent permissions, and supports
  `SKILL.md` Skills and a custom provider URL (our gateway). Goose has no external approval hook in headless runs;
  OpenClaw has no per-run system prompt. The platform owns orchestration; only `src/yuno/runtime/` knows OpenCode.
- **Why Python 3.13 + FastAPI** ([ADR 0003](docs/adr/0003-python-fastapi-backend.md)): most of the work is
  orchestration, validation and evaluation, where Pydantic and FastAPI give typed boundaries and an OpenAPI
  contract for free. Go or Kotlin (suggested by the brief) would have meant hand-writing more of that; the
  orchestrator is stateless over Postgres, so it can be ported behind the same contract.

## Adding a Workflow Template

A template is one entry in `seeds/workflows.yaml` (story 104). Nothing else needs to change.

1. Add the Agents it uses to `seeds/agents.yaml` (name, role, system prompt, model, `tools`, `output_contract`,
   and `runtime_profile: sandboxed` for an Agent that needs a shell). A Tool an Agent names must be a platform
   Tool (`src/yuno/tools/registry.py`); a sandboxed Agent reaches only the Tools in `SANDBOX_TOOLS`.
2. Add the Workflow to `seeds/workflows.yaml` with a `template:` key, the template's name (lowercase letters,
   digits and dashes), plus `name`, `description`, `start`, `nodes` and `edges`, exactly like a Workflow body of
   `POST /workflows`:

   ```yaml
   - name: Dev pipeline
     template: dev-pipeline
     description: >-
       What the template does, shown in the template picker.
     start: coder
     nodes:
       - {id: coder, kind: agent, agent: Coder, label: Write and test code}
       - {id: done, kind: end, end_status: completed}
     edges:
       - {id: finish, source: coder, target: done, is_default: true}
   ```

   The template is validated like any Workflow when it is saved: a node whose Agent has a Side-effecting Tool needs
   an `approval == rejected` edge, every loop needs `max_traversals` and `on_exhausted`.
3. `yuno seed` (run by `make run` on start) creates missing Agents and the template Workflow. `GET /templates`
   lists every template with the Agents it needs, and `POST /templates/{name}/instantiate` with `{"name": ...}`
   saves a copy as a new Workflow that can be changed like any other; in the UI that is **New from template**.
4. Add a test that loads it, as `tests/unit/test_s11_units.py` does for the shipped templates (it validates every
   template against the seeded Agents), and run `make test`.

## Adding a messaging channel

A channel is one adapter class (story 105); ingress, the inbox, the processor and the orchestration code are
shared and don't change.

1. Implement the `ChannelAdapter` protocol from `src/yuno/channels/base.py` in a new module next to
   `src/yuno/channels/telegram.py`:
   - `verify(headers)`: True only if the request proves it came from the channel (shared secret or signature).
     It runs before anything is parsed or stored.
   - `parse(payload)`: the `InboundMessage` in a webhook update, or None for updates to ignore.
   - `is_allowed(chat_key)` and `allowlist_size`: the channel's allowlist of chats. A chat not on it never reaches
     an Agent.
   - `send(chat_key, text)`: deliver a reply, redacting the text first.
   - `configured`: whether its credentials are set (never the credentials themselves). Read them from settings.
2. Add the channel's name to `ChannelName` in `src/yuno/domain/models.py`, and return the adapter from
   `adapter_for` in `src/yuno/channels/adapters.py`.
3. Add its webhook route to `src/yuno/channels/ingress.py`, following the Telegram route: verify, parse, check the
   allowlist, write the inbox, then answer 200.
4. Add its secrets and allowlist variables to `src/yuno/settings.py`, `.env.example` and the ingress service in
   `compose.yaml` (ingress gets only what it needs).
5. Test it with recorded webhook payloads as fixtures in `tests/fixtures`: a bad or missing secret, a duplicate
   update, a chat not on the allowlist, and a reply, as `tests/unit/test_s5_channels.py` and
   `tests/integration/test_s5_telegram.py` do for Telegram. Then run `make test`.
