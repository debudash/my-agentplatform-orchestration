# Yuno Agent Orchestration Platform

A platform for configuring AI Agents, wiring them into Workflows, running them with limits and a live Decision
Trace, and letting humans approve every side effect before the platform carries it out. It ships with two Workflow
Templates: decline-spike triage for payments operations, and a development pipeline whose Coder runs model-written
code in a network-isolated sandbox.

- Product spec: [docs/PRD.md](docs/PRD.md). Vocabulary: [GLOSSARY.md](GLOSSARY.md).
- Design: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md), [docs/DECISIONS.md](docs/DECISIONS.md), [docs/adr/](docs/adr/).
- Operations: [docs/RUNBOOK.md](docs/RUNBOOK.md). Production mapping: [docs/DEPLOY.md](docs/DEPLOY.md).
- Contributor rules (coding standards, testing, bug-fix protocol): [AGENTS.md](AGENTS.md).

## Setup

You need Docker (with Compose v2) and `make`. Nothing else runs on the host.

```bash
make run        # creates .env from .env.example, builds and starts everything, waits until ready
```

- UI: http://127.0.0.1:8780 · API docs: http://127.0.0.1:8700/docs
- `make test` runs the unit and integration tests in an isolated compose project with the scripted model;
  `make eval` scores the Agents offline from the committed Cassettes. `make help` lists every target.

## Configuration

All configuration is environment variables read by `src/yuno/settings.py`; `.env.example` names them. Compose
passes each service only the variables it needs, so secrets reach only their owners.

| Variable | What it does |
|---|---|
| `ANTHROPIC_API_KEY` | Live model calls through the gateway. Without it the platform runs offline (replay). |
| `GATEWAY_MODE` | `auto` (live with a key, else replay), `live`, `replay` or `scripted` (tests). |
| `DAILY_BUDGET_USD` | The platform's live spend per UTC day. |
| `TELEGRAM_BOT_TOKEN`, `TELEGRAM_WEBHOOK_SECRET`, `TELEGRAM_ALLOWED_CHAT_IDS`, `PUBLIC_WEBHOOK_URL` | The Telegram channel. Leave empty to use the channel simulator. |
| `APPROVAL_TTL_HOURS`, `MAX_ROUTE_SHIFT_PCT`, `BLOCKED_PROVIDERS`, `MAX_MERCHANTS_PER_RUN` | Approval expiry and Routing Change guardrails. |

## Demo

1. `make run`, open the UI, and pick the user `ana` (Operator) in the user switcher.
2. **Workflows → New from template → Decline triage.** Run it: the Analyst finds the planted PRV_B decline spike,
   the Reviewer checks it against the evidence, and the Operator proposes a Routing Change.
3. Switch to `ben` (Approver), open **Approvals**, read the evidence and approve. The executor carries out exactly
   the approved arguments with an idempotency key; the Run view shows the whole Decision Trace live.
4. **Workflows → New from template → Dev pipeline.** The Coder writes and tests code in `opencode-sandbox`, which
   can reach only the model gateway and its own tool server; it stages the file, the CodeReviewer reads and
   approves it, and the Deployer proposes its release. Only after `ben` approves does the platform write the file
   to `data/released/<run id>/`, with its SHA-256 next to it. The platform never executes it.
5. Optional: `make tunnel` connects a real Telegram bot (see [docs/RUNBOOK.md](docs/RUNBOOK.md)).

## Architecture

One Python package (`src/yuno`) with a start command per service (`api`, `worker`, `gateway`, `tools`,
`sandbox-tools`, `ingress`), two OpenCode runtimes (`opencode` and the isolated `opencode-sandbox`), Postgres, and a
React UI in `web/`. Agents only propose: Handoffs are validated against Output Contracts, side effects become
Proposed Actions, and the executor runs them after an Approval. Network zones, sequences, the data model and the
threat model are in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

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
