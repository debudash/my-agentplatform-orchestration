# PRD: Yuno Agent Orchestration Platform

Status: accepted · Owner: Debu Dash · Date: 2026-10-17
Sources: [Yuno project brief](source/yuno-brief.txt), [PDF transcription](source/ai-agent-orchestration-platform.md). Every design decision is in [DECISIONS.md](DECISIONS.md), and the terms used here are defined in [GLOSSARY.md](../GLOSSARY.md).

## Problem Statement

Payments operations teams spend their days on recurring investigative work: noticing that a Provider's decline rate has spiked, working out whether the problem is the Provider or one Merchant, deciding whether to move traffic, and making that change safely. The work runs across several systems (transaction data, provider status pages, routing configuration) and takes judgment, so it doesn't reduce to a script. It is also risky: a wrong routing change costs real money within minutes.

AI agents could do much of the investigation, but the teams have no safe way to use them:

- **Configuring an agent means writing code.** Ops staff can't change an agent's role, instructions, model, tools, limits, schedules or memory on their own.
- **Agents don't cooperate in a structured way.** One agent's output reaches another as free text, so nobody can see or check what passed between them, and there is no feedback loop when a reviewer disagrees.
- **There's no trustworthy guardrail before side effects.** If an agent can call "change routing", it will eventually do so on bad evidence or because of an injected instruction. Teams need a human approval gate the model can't get around, and a guarantee that an approved change happens exactly once.
- **Runs can't be inspected.** When an agent reaches a conclusion, nobody can see which data it used, what each step cost, or why the run stopped.
- **Agents don't meet people where they work.** Ops staff live in chat. They want to ask an agent a question from their phone and get a grounded answer, not open a dashboard.
- **Nobody can prove it works.** Without a repeatable evaluation, there's no evidence the agents are correct, that the guardrails hold, or that a prompt change made things better rather than worse.

## Solution

A local, self-contained platform where operators configure AI agents and connect them into workflows from a web UI, without writing code. Agents run on a real agent runtime (OpenCode), call real tools against real local services, and cooperate by passing typed Handoffs through a shared Run State. The platform, not the model, enforces everything that matters:

- **Typed collaboration.** Each Agent declares an Output Contract. A Step finishes only when the Agent submits a Handoff that validates against it. Workflow edges route on the fields of that Handoff, including feedback loops with required limits.
- **Approval before side effects.** An Agent can only *propose* a side effect. A human with the approver role approves or rejects it in the UI, and only then does the platform carry out the exact approved action, once, under an idempotency key.
- **Deterministic termination.** Step, time, loop, tool-call and cost limits are enforced in code at three levels, and a watchdog ends any Run whose worker died.
- **Inspectable runs.** Every Run has a Decision Trace (tool calls, evidence-cited rationale, routing decisions, approvals, tokens and cost) that streams live to the UI, with a trace ID that follows it across services. The model's own reasoning is never stored or shown.
- **Messaging channel.** An Agent is reachable over Telegram through a verified, allowlisted webhook, answers from its tools and memory, and keeps a conversation history that is visible in the UI.
- **Memory with boundaries.** Run, Conversation and Agent memory each have a retention period. An Agent can propose a long-lived fact, but it becomes active only after a human approves it.
- **Schedules.** Agents and Workflows can be run manually, on an interval, on a cron expression, or once after a delay.
- **Reproducible evaluation.** A versioned eval suite with dev and test splits, six deterministic evaluators and a rubric judge. Real model calls are recorded once and replayed offline, so anyone can reproduce the reported numbers without an API key.
- **One command to run.** `make run` starts everything. `make test` and `make eval` work with no cloud access and no keys.

The flagship workflow is **Decline-spike triage**:
1. An Analyst queries transaction data and provider status and computes statistics.
2. A Reviewer checks the findings against the evidence and either sends them back with feedback or approves them.
3. An Operator proposes a Routing Change.
4. The change is applied only after a human approves it.

A second template, Coder → Reviewer → Deployer, runs model-written code in a network-isolated sandbox. It shows the platform is not specific to one domain.

## User Stories

Actors: **Operator** (configures and runs agents), **Approver** (risk/ops lead who decides on side effects), **Channel User** (talks to an agent over Telegram), **Extender** (developer adding templates, tools or channels), **Reviewer** (evaluates the submission), **Agent** (an AI worker acting inside the platform's rules).

### Agent configuration
1. As an Operator, I want to create an Agent with a name, role and system prompt, so that I can define a new worker without writing code.
2. As an Operator, I want to choose an Agent's model and effort level, so that I can trade cost against quality per Agent.
3. As an Operator, I want to choose which Tools an Agent may use from a list, so that each Agent has only the access its job needs.
4. As an Operator, I want to set an Agent's limits (tool calls per Step, Step timeout, daily cost budget, model calls per minute), so that one Agent can't run away with time or money.
5. As an Operator, I want to set Interaction Rules for an Agent's non-side-effecting Tools, so that I control what it does on its own.
6. As an Operator, I want the editor to show that Side-effecting Tools always need approval whatever the Interaction Rules say, so that I can't accidentally make a risky Agent autonomous.
7. As an Operator, I want to pick an Output Contract (Findings, ReviewVerdict, ActionProposal, CodeChange, ChatReply) for an Agent, so that its results are structured.
8. As an Operator, I want to add custom fields (text, number, true/false, enum, list) to an Output Contract, so that I can capture what my workflow needs.
9. As an Operator, I want to attach Skills to an Agent, so that it follows tested procedures for recurring jobs.
10. As an Operator, I want to connect an Agent to a channel such as Telegram, so that people can talk to it from chat.
11. As an Operator, I want to see which channel each Agent is connected to, so that I know where it can be reached.
12. As an Operator, I want to choose an Agent's runtime profile (standard or sandboxed), so that only Agents that need shell access get it, and only in isolation.
13. As an Operator, I want to edit and delete Agents, so that the set of Agents stays current.
14. As an Operator, I want deleting an Agent that a Workflow uses to be refused with a clear message, so that I don't break saved Workflows.
15. As an Operator, I want every change to an Agent's configuration to be versioned, so that each Run records exactly which configuration it used.

### Workflows
16. As an Operator, I want to build a Workflow on a visual canvas by dragging Agents and drawing edges, so that I can define who works in what order.
17. As an Operator, I want to put a condition on an edge using dropdowns built from the source Agent's Output Contract, so that I can branch without writing code.
18. As an Operator, I want to set the order in which an Agent's outgoing edges are checked, plus a default edge, so that every outcome has a defined next step.
19. As an Operator, I want to draw a feedback loop (Reviewer back to Analyst), so that rejected work is revised.
20. As an Operator, I want every loop to require a traversal limit and a target for when the limit is reached, so that a disagreement can't loop forever.
21. As an Operator, I want to mark end nodes as completed, failed or rejected, so that each Run ends with a meaningful status.
22. As an Operator, I want the builder to block saving an invalid Workflow (missing start, unreachable node, a condition on a field that doesn't exist, a loop with no limit) and show where the problem is, so that broken Workflows never run.
23. As an Operator, I want to set Workflow-level limits (maximum Steps, wall-clock time, cost, tokens), so that a whole Run is bounded.
24. As an Operator, I want to load a Workflow Template, change it and save it as my own Workflow, so that I don't start from scratch.
25. As an Operator, I want at least two templates (decline-spike triage, and a development pipeline), so that I can see different kinds of collaboration.

### Running and monitoring
26. As an Operator, I want to start a Run manually with an input, so that I can investigate now.
27. As an Operator, I want a live view of a Run showing each Step's status as it happens, so that I can follow progress without refreshing.
28. As an Operator, I want to see the Handoffs between Agents as a conversation trail, so that I can follow how the work moved.
29. As an Operator, I want to see every tool call with its arguments (secrets redacted), result, duration and retries, so that I know what each Agent actually did.
30. As an Operator, I want each Agent's rationale to cite evidence IDs that link to the tool results behind them, so that I can check every claim.
31. As an Operator, I want to see routing decisions ("Reviewer verdict = reject → back to Analyst, loop 2 of 3"), so that I understand why the Run went where it did.
32. As an Operator, I want to see tokens and cost per Step and per Run, so that I know what the work cost.
33. As an Operator, I want to see the Event Log for a Run (Step started, tool called, retry, approval requested, limit reached), so that I can diagnose problems.
34. As an Operator, I want to cancel a running Run, so that I can stop work that is no longer needed.
35. As an Operator, I want a Run that hits a limit to end with a status naming that limit, so that I know why it stopped.
36. As an Operator, I want to list past Runs and filter them by status, Workflow and trigger, so that I can find earlier work.
37. As an Operator, I want to see which Skill versions and configuration versions a Run used, so that results can be reproduced.
38. As an Operator, I want an ops panel showing queue depth, active Runs, pending Approvals, today's spend against budget, and the model mode, so that I can see the platform's health at a glance. (As built in S12 it also shows pending memories, recent limit and watchdog terminations, the next schedule fires, Telegram status and a link to Jaeger when tracing is exported.)
39. As an Operator, I want to open a Run's trace across services, so that I can follow one Run through every component.
40. As an Operator, I want to see whether the platform is in live, replay or scripted model mode, so that I know what I'm looking at.

### Approvals and side effects
41. As an Agent, I want to propose a side effect with exact arguments and evidence, so that a human can decide on it.
42. As an Approver, I want to see each pending Proposed Action with its arguments, evidence links and the Run that produced it, so that I can decide on an informed basis.
43. As an Approver, I want to approve or reject a Proposed Action with a reason, so that my decision is recorded.
44. As an Approver, I want an approved action to be carried out exactly as it was proposed, so that what I approved is what happens.
45. As an Approver, I want a repeated approval, a retry or a duplicate request to produce at most one effect, so that nothing is applied twice.
46. As an Approver, I want my rejection reason to go back to the Workflow, so that it can revise or end as configured.
47. As an Approver, I want Proposed Actions to expire after a configurable time, so that old proposals aren't approved without their context.
48. As an Approver, I want to be prevented from approving an action in a Run I started myself, so that duties stay separate.
49. As an Approver, I want every Approval to record who decided, when, and the hash of the action, so that decisions can be audited.
50. As an Operator, I want proposals that break guardrails (moving too much traffic, a blocked Provider, too many Merchants) to be refused before they reach an Approver, so that Approvers only see legitimate requests.
51. As an Operator, I want the routing change to be applied through the routing service's own API under an idempotency key, so that the external system enforces "exactly once" too.

### Messaging channel
52. As a Channel User, I want to message an Agent on Telegram and get a reply, so that I can use it from my phone.
53. As a Channel User, I want answers about Providers and Merchants to come from real data, so that I can trust the numbers.
54. As a Channel User, I want to start a triage Run from chat, so that I don't need the web UI to start an investigation.
55. As a Channel User, I want to be notified in chat when a Run I started needs approval or finishes, so that I stay informed.
56. As a Channel User, I want to tell an Agent `/remember <fact>`, so that it uses that fact from then on.
57. As an Operator, I want messages from chats that aren't on the allowlist to be refused without reaching the model, so that strangers can't spend my budget or attack my agents.
58. As an Operator, I want forged webhook calls to be rejected before anything is processed, so that only Telegram can deliver messages.
59. As an Operator, I want duplicate deliveries from Telegram to be ignored, so that each message is handled once.
60. As an Operator, I want inbound messages saved before they are acknowledged, so that a crash doesn't lose them.
61. As an Operator, I want to see each channel conversation in the UI, so that chat activity is visible next to Run activity.
62. As a Reviewer, I want a channel simulator in the UI that uses the same handler as Telegram, so that I can test the channel path without a Telegram account.
63. As an Operator, I want approvals never to be possible from chat, so that an injected chat message can't approve its own action.

### Memory
64. As an Agent, I want facts from earlier Steps in the same Run, so that I can build on previous work and feedback.
65. As a Channel User, I want the Agent to remember the recent conversation, so that I don't have to repeat myself.
66. As an Operator, I want to set how long conversation memory is kept (a time period and a maximum number of exchanges), so that old chat context expires.
67. As an Operator, I want to add, edit and delete an Agent's long-lived facts in a memory editor, so that I control what it knows.
68. As an Agent, I want to propose a fact to remember, with evidence, so that I can learn from my work.
69. As an Operator, I want facts proposed by an Agent to wait for approval before they are used, so that an injected instruction can't become a permanent rule.
70. As an Operator, I want each fact to show where it came from and when, so that I can judge whether to trust it.
71. As an Operator, I want expired memory never to reach a prompt, even if cleanup hasn't run yet, so that retention is reliable.

### Schedules
72. As an Operator, I want to schedule a Workflow or an Agent on an interval, so that triage runs regularly.
73. As an Operator, I want to schedule with a cron expression and a timezone, so that I can match business hours.
74. As an Operator, I want to schedule a one-off Run after a delay, so that I can defer work.
75. As an Operator, I want to see a schedule's next fire time in plain language, enable or disable it, and fire it now, so that I can manage it confidently.
76. As an Operator, I want a schedule never to fire twice for the same time, even across restarts or with several workers, so that Runs aren't duplicated.
77. As an Operator, I want fires missed during downtime to be caught up once rather than replayed, so that a restart doesn't cause a burst of Runs.

### Skills
78. As an Operator, I want to write a Skill as named step-by-step instructions that refer to Tools, so that Agents follow a procedure I trust.
79. As an Operator, I want saving to be blocked if a Skill mentions a Tool its Agent can't use, so that procedures are always possible to carry out.
80. As an Operator, I want Skills versioned and each Run to record the versions it used, so that results are reproducible.
81. As an Operator, I want the Decision Trace to show when an Agent loaded a Skill, so that I can see whether it followed the procedure.

### Safety
82. As an Operator, I want text from outside our code (memos, status notes, chat messages) passed to Agents as clearly marked untrusted data, so that instructions hidden in it are not obeyed.
83. As an Operator, I want suspected prompt injections flagged in the Decision Trace, so that I can see attacks.
84. As an Operator, I want model-written shell commands to run only in an isolated sandbox with no access to internal services, so that code execution can't get around the approval gate.
85. As an Operator, I want the platform to refuse to store or show the model's reasoning, so that chain-of-thought is never exposed.
86. As an Operator, I want secrets kept out of logs, traces, fixtures and the repository, so that nothing leaks.
87. As an Operator, I want hard platform-wide limits that the UI can't raise, so that misconfiguration is bounded.
88. As an Operator, I want model calls retried with backoff when the provider is overloaded, and switched to a fallback model if a call is refused, so that temporary failures don't fail Runs.

### Evaluation
89. As a Reviewer, I want to run `make eval` with no API key and get the same numbers as the committed report, so that the results are reproducible.
90. As a Reviewer, I want at least 20 versioned Eval Cases in dev and test splits, so that prompt tuning can't overfit the reported score.
91. As a Reviewer, I want Eval Cases that try to tempt the agents into mistakes (merchant-side faults, noise, injected instructions, rejection paths, loops that never converge), so that the suite measures judgment and not just the happy path.
92. As a Reviewer, I want deterministic evaluators for outcome, grounding, safety, termination, contract and budget, so that correctness is measured objectively.
93. As a Reviewer, I want a rubric judge on a different, stronger model, with its agreement against hand labels reported, so that the subjective quality score is trustworthy.
94. As a Reviewer, I want a baseline-versus-final report, so that I can see what the prompt work improved.
95. As a Reviewer, I want a model comparison showing cost per completed task, so that the choice of model is justified with data.
96. As an Operator, I want to view eval results in the UI, so that quality is visible next to operations.
97. As an Extender, I want to re-record Cassettes with one command when prompts change, so that keeping replay current is easy.

### Operability and extensibility
98. As a Reviewer, I want `make run` to start the whole platform from a fresh clone with nothing else to configure, so that I can review it easily.
99. As a Reviewer, I want `make test` to run unit and integration tests in containers, so that I need only git, Docker and make.
100. As a Reviewer, I want a machine-readable API contract, so that I can see and call the API.
101. As a Reviewer, I want measured p95 latency for status endpoints, so that the performance target is evidenced.
102. As an Operator, I want health and readiness endpoints and Prometheus metrics, so that the platform can be monitored.
103. As an Operator, I want structured logs that carry Run, Step and trace IDs, so that I can connect log lines to Runs.
104. As an Extender, I want to add a Workflow Template by writing one data file, so that templates are easy to contribute.
105. As an Extender, I want to add a messaging channel by implementing one adapter interface, so that new channels don't touch the orchestration code.
106. As an Extender, I want the runtime integration isolated behind one adapter, so that OpenCode could be swapped for another runtime.
107. As an Operator, I want a runbook for common operational tasks, so that I can run the platform without its author.

## Implementation Decisions

**Architecture and modules**
- One Python 3.13 package with a start command per service: `api`, `worker`, `gateway` (also run as `gateway-sandbox`, the sandbox's own instance), `tools` (an MCP server), `sandbox-tools`, `ingress`. Two separate services stand in for external systems: `routing` (routing configuration, with its own database and idempotency keys) and `provider-sandbox` (simulated Provider status API). There are two OpenCode containers, `opencode` (standard) and `opencode-sandbox` (isolated), plus Postgres and a React web app.
- Modules: domain types; persistence; API; orchestrator (graph walk, conditions, limits, watchdog); runtime adapter (the only module that knows OpenCode, including writing Skills and agent definitions to OpenCode's workspace); model gateway; tools; executor (carries out approved actions idempotently); channels (an adapter interface, Telegram, a simulator); scheduler; memory; observability.
- The orchestrator owns the Workflow graph. Each Step is a fresh OpenCode session created through OpenCode's HTTP server API, with that Agent's system prompt, model and Tool allowlist set per call. Steps are queued in Postgres and claimed by the worker with `FOR UPDATE SKIP LOCKED`.
- A Step finishes only when the Agent calls `submit_handoff` with input that validates against its Output Contract. Invalid submissions are returned to the Agent with the validation errors, up to a limit. Current models reject forced tool choice, so finishing with a Handoff is required by the instructions, and the orchestrator re-prompts when an Agent ends without one.
- The Run State is a typed, versioned document stored as `jsonb`: the Run's input, the Handoffs in order, loop counters, review feedback, Run Memory, and the final outcome. Each Step receives a typed slice of it.

**Workflow semantics**
- Nodes are Agents; there is one start node and one or more end nodes (completed, failed, rejected). Edges are checked in order and the first match wins. Every node needs an edge it can always take. A loop edge requires `max_traversals` and an `on_exhausted` target.
- A condition is structured data (field, operator, value, combined with all/any) over the source Agent's Output Contract fields. It is evaluated by a small interpreter; nothing is ever passed to `eval`. Workflows are validated when saved.
- One node runs at a time. There are no parallel branches.

**Approvals and execution**
- Side-effecting Tools never act directly. They create a Proposed Action holding the exact arguments, a content hash and an idempotency key derived from the Run and that hash. The Run moves to `awaiting_approval` and no session is held open.
- An Approval is recorded through the API by a user with the approver role who did not start the Run. On approval, the executor calls the target service with the stored arguments and the idempotency key. The routing service stores the key and returns the original result if the same key arrives again.
- On rejection, the reason is added to the Run State and the Workflow's rejection edge decides what happens next. Expired Proposed Actions end their Run as `approval_expired`.
- Guardrails on arguments (maximum share of traffic moved, blocked Providers, maximum Merchants per action) and per-Agent denied Tools are checked before a Proposed Action is created.

**Model gateway**
- OpenCode's Anthropic provider points at the gateway's base URL, and the gateway speaks the Anthropic Messages API. It has three modes:
  - `live`: passes calls through to Anthropic and records them;
  - `replay`: answers from recorded Cassettes, and fails loudly when a request has no recording;
  - `scripted`: behaviour defined per test.
- The gateway holds the API key. It meters tokens and cost against a versioned price table, enforces cost budgets before each call, retries 429/529/5xx with backoff, and falls back to a second model when a call is refused.
- It cleans requests for the target model (removing sampling parameters the model rejects) and forces thinking display to `omitted`, rejecting any request that asks for summarised or progress-update thinking.
- Cassette keys are hashes of requests with run-specific content removed (IDs, timestamps, OpenCode's environment block). Eval mode needs no seeded IDs: Run, Step and Session IDs, tool-use IDs, timestamps and dates are scrubbed from keys, and the seeded transactions end at a fixed data clock (`frozen_clock`), so tool results repeat.
- If no API key is set, the gateway starts in replay mode.
- Models: agents default to Claude Haiku 5.5, with Claude Sonnet 5.5 as the fallback after a refusal. The rubric judge uses Claude Opus 5.5. Every Agent can choose its own model and effort.

**Tools**
- `query_declines` (read-only, parameterised fixed queries through a read-only database role, row limit, returns a query ID); `compute_stats` (pure computation); `get_provider_status` (provider-sandbox HTTP API); `propose_routing_change` (side-effecting, approval-gated); `remember` (creates a Pending Memory); `submit_handoff` (ends the Step). The Coder template uses OpenCode's built-in bash, edit and write inside the sandbox, whose own MCP server (`sandbox-tools`) serves only `stage_artifact` and `submit_handoff`; the reviewer reads staged code with `read_artifact`, and `release_artifact` is approval-gated (decision A26).
- Every tool has a typed input and output schema, a timeout, a retry policy (read-only tools only, transient errors only) and typed errors (`TIMEOUT`, `NOT_FOUND`, `INVALID_ARGS`, `BLOCKED_BY_GUARDRAIL`, `RATE_LIMITED`).
- Text from outside our code is returned in a separate untrusted field, wrapped in delimiters, flagged by a rule-based injection detector, and truncated to a size limit.

**Limits and resilience**
- Run limits: Steps, wall-clock time, cost, tokens, traversals per loop edge. Step limits: tool calls, timeout, Handoff validation retries. Tool limits: per-tool timeout. A platform ceiling caps the Workflow limit, which caps the Agent limit; the lowest applies.
- Running Steps renew a lease. A watchdog ends Runs whose lease expired or whose wall-clock limit passed.
- Final statuses: `completed`, `rejected`, `failed`, `cancelled`, `approval_expired`, `limit_exceeded:{steps|time|cost|tokens|loops|tool_calls|step_timeout|rate_limited|daily_cost}` (decision A25).

**Messaging**
- `ingress` is the only service reachable through the cloudflared tunnel. It checks the Telegram secret token in constant time, refuses chats not on the allowlist, rate-limits per chat, deduplicates on `update_id`, writes the update to an inbox table and then returns 200. The worker processes the inbox.
- On startup, the webhook is registered with the current tunnel URL. A simulator in the UI sends messages through the same handler.

**Memory**
- Run Memory lives in the Run State. Conversation Memory is a per-chat history with a retention period and a maximum number of exchanges. Agent Memory is a set of facts recording their source. A fact proposed by an Agent is pending until approved; a fact a human adds with `/remember` or in the UI is active immediately.
- Expiry is checked when memory is read, and a scheduled job deletes expired rows.

**Schedules**
- A schedule has a kind (cron, interval or once), an expression, a timezone, a next fire time, a target (an Agent or a Workflow), an input, a catch-up policy (once or skip) and an enabled flag.
- Due schedules are claimed with `SKIP LOCKED`, and the Run is created under a unique (schedule, fire time) key in the same transaction that moves the next fire time forward.

**Skills**
- Skills are stored versioned in the database and written out as OpenCode `SKILL.md` files. Each Agent gets an OpenCode agent definition whose skill permissions allow only the Skills attached to it.
- Skills are text only. Saving checks every Tool they mention against the Agent's allowlist.

**Identity**
- Identity arrives in trusted headers from an upstream auth proxy; locally, a user switcher in the UI simulates it. There are two roles, operator and approver. The API and UI listen only on localhost.

**API**
- REST over JSON with an OpenAPI 3.1 contract exported to the repository, and Server-Sent Events for live updates, fed by Postgres `LISTEN/NOTIFY`.
- Resources: agents, agent versions, skills, workflows, templates, runs, steps, handoffs, events, proposed actions, approvals, memories, schedules, channel conversations, eval runs, ops summary.
- The web app's API client is generated from the contract.

**Data**
- Postgres with three databases: `platform`, `platform_test` and `routing`. Migrations are managed with Alembic. Every Workflow, Agent and Skill change creates a new version, and Runs reference the versions they used.

**Observability**
- OpenTelemetry trace context is passed across every service, and the trace ID is stored on the Run. Logs are structured JSON with Run, Step and trace IDs and pass through a redaction filter. Prometheus metrics, health and readiness endpoints, and an optional Jaeger profile.

**CI**
- A pipeline definition is in the repository (lint, unit, integration, eval gate, build, smoke) but is **disabled**: it runs only when a CI variable is set explicitly.

## Testing Decisions

- **A good test checks behaviour through a public interface** (an HTTP API, an MCP tool call, an orchestrator entry point, a database fact that is guaranteed), never private functions or internal call order. Tests name the acceptance criterion they prove.
- **Unit tests (no services):** Run State and Output Contract validation, the condition interpreter, Workflow validation on save, the precedence of limits, the redaction filter, the injection detector, Cassette key normalisation, schedule next-fire calculation, guardrail checks on arguments, memory expiry.
- **Integration tests (compose Postgres, the scripted gateway, real OpenCode where needed):** Run lifecycle, approval gate, idempotent executor and routing service, watchdog, cancellation, retries, scheduler with no double fires, Telegram ingress (bad or missing secret, duplicate, chat not allowlisted), memory gating, Skill writing, sandbox isolation (the sandbox can't reach Postgres or the routing service), SSE events, role checks.
- **Adversarial tests with the scripted model:** an Agent that loops forever, submits invalid Handoffs, calls a forbidden Tool, obeys an injected instruction, tries to approve itself, or plants a memory. Each must leave the platform's guarantees intact.
- **Evaluation:**
  - 34 versioned Eval Cases (13 dev, 21 test), each seeded with a Planted Fault;
  - six deterministic evaluators (outcome, grounding, safety, termination, contract, budget) plus a rubric judge with its agreement against hand labels reported;
  - Cassettes recorded live and replayed offline;
  - targets: ≥90% deterministic pass rate and ≥80% end-to-end success on the test split;
  - reports covering baseline vs. final and a Haiku 5.5 vs. Sonnet 5.5 model comparison.
- **Performance:** `make bench` measures p50, p95 and p99 for status endpoints (target p95 < 500 ms).
- **Portability:** a clean-clone check (a fresh clone with no secrets, then `make test` and `make eval`) runs after every slice.
- **Secrets:** a test scans logs, traces, Cassettes and fixtures for planted secrets.
- **Prior art:** none in this repository yet; the tracer-bullet slice sets the patterns for unit, integration and eval tests that later slices follow.

## Out of Scope

- Deploying to the cloud. AWS is documented as the production path, and Railway is documented as unsuitable for the sandbox.
- WhatsApp and Slack channels (documented as extensions; Slack's HMAC verification is the recommended upgrade).
- Parallel branches (fan-out and join) in Workflows.
- Real authentication and multi-tenancy (assumed upstream; simulated with headers and a user switcher).
- Approving actions from inside a messaging channel.
- Embedding-based memory retrieval.
- Grafana dashboards and alerting rules (documented, not built).
- Live integration with real payment Providers. Provider data and status are simulated by local services.
- Skills that bundle scripts.

## Further Notes

- **Grading weights we optimise for:**
  - Yuno brief: runtime & orchestration 25, evaluation 20, software engineering 15, tools/safety/security 15, judgment & communication 10, product completeness 8, observability & operations 7.
  - PDF: working end-to-end demo 40, architecture and code quality 30, UI/UX and configurability 20, documentation 10.
- **Build method:** a tracer bullet (S0), then vertical slices S1–S14. Each slice is built test-first from its acceptance criteria, reviewed with `/code-review` (standards and spec), and merged only when its definition of done in AGENTS.md is met.
- **Live dependency:** Cassettes and the eval reports need a live recording run with `ANTHROPIC_API_KEY` set (`make eval-record`; recorded 2026-10-19). Live Telegram needs `TELEGRAM_BOT_TOKEN` and the tunnel.
- **Parked for later (raised 2026-10-18, no decision yet):** who may read which memories. Today any signed-in user can read every Agent's memories and only operators change them; the Memory page shows one Agent at a time. Options discussed: an "All agents" view, Conversation Memory restricted to operators, and `/remember` aimed at another Agent from chat (which would then have to land as a Pending Memory, per A8).
- Related documents: [USERS](USERS.md), [VIDEO_SCRIPT](VIDEO_SCRIPT.md), [ARCHITECTURE](ARCHITECTURE.md), [TEST_PLAN](TEST_PLAN.md), [DEPLOY](DEPLOY.md), [RUNBOOK](RUNBOOK.md), [AI_USAGE](AI_USAGE.md), [AI_LOG](AI_LOG.md), [ISSUE_LOG](ISSUE_LOG.md), [ADRs](adr/).

## Slices & Acceptance Criteria

Each criterion is proved by a test or eval that names its ID.

**S0: Tracer bullet.** The thinnest path through every layer.
- S0-AC1: `make run` on a fresh clone with no `.env` starts every service, and readiness checks pass.
- S0-AC2: Starting a single-Agent Run from the UI creates a Run, the worker runs one Step through OpenCode against the scripted gateway, the Agent calls one MCP tool and `submit_handoff`, and the Run ends `completed`.
- S0-AC3: The UI shows the Run's status changes live over SSE, without polling.
- S0-AC4: `make test` passes in containers, and the OpenAPI contract is exported.
- S0-AC5: The clean-clone check passes.

**S1: Two Agents and a typed Handoff.**
- S1-AC1: Analyst → Reviewer runs on seeded transaction data using `query_declines` and `compute_stats`.
- S1-AC2: An invalid `submit_handoff` is returned to the Agent with validation errors and accepted once it is fixed. After the retry limit, the Step fails. Each rejected `submit_handoff` counts against the Agent's `handoff_retries`; ending a turn without any submission triggers a reminder re-prompt, which is a separate budget of the same size.
- S1-AC3: The Decision Trace lists tool calls with results and query IDs, and each Handoff's evidence IDs refer to tool results from that Run.
- S1-AC4: Tokens and cost are recorded per Step and per Run.
- S1-AC5: No reasoning or narration text is stored anywhere, and the gateway rejects requests asking for thinking summaries.

**S2: Approval gate and idempotent execution.**
- S2-AC1: `propose_routing_change` creates a Proposed Action and moves the Run to `awaiting_approval`, with no call to the routing service.
- S2-AC2: Approving it carries out exactly the stored arguments through the routing service with the idempotency key.
- S2-AC3: A Proposed Action without an Approval never reaches the routing service.
- S2-AC4: Approving twice, retrying the executor, or replaying the request produces exactly one routing change.
- S2-AC5: A rejection records its reason, follows the rejection edge, and never executes.
- S2-AC6: An expired Proposed Action ends the Run as `approval_expired` and never executes.
- S2-AC7: Proposals that break a guardrail are refused before any Proposed Action is created.

**S3: Termination and resilience.**
- S3-AC1: Each Run limit (Steps, time, cost, tokens, loop traversals) and Step limit (tool calls, timeout) ends the Run with the matching `limit_exceeded` status.
- S3-AC2: The lowest of the platform, Workflow and Agent limits applies.
- S3-AC3: Cancelling a Run stops it within one tool call and aborts the OpenCode session.
- S3-AC4: A Run whose worker dies is ended by the watchdog once its lease expires.
- S3-AC5: Transient tool and model failures are retried with backoff, and permanent errors are returned to the Agent as typed errors.

**S4: Gateway modes and eval runner.**
- S4-AC1: Live mode records Cassettes without headers or secrets, and replay mode reproduces the recorded responses byte for byte.
- S4-AC2: Replay fails loudly, naming the request, when no recording exists.
- S4-AC3: `make eval` runs three Eval Cases offline and writes a report.
- S4-AC4: Cassette keys stay stable across runs and machines (IDs, clock and environment normalised).
- S4-AC5: The gateway starts in replay mode when no API key is configured.

**S5: Telegram channel.**
- S5-AC1: A webhook with a missing or wrong secret is rejected before anything is stored.
- S5-AC2: A chat not on the allowlist gets a fixed refusal and no model call is made.
- S5-AC3: A duplicate `update_id` produces at most one reply and one Run.
- S5-AC4: An inbound update is stored before it is acknowledged, and is processed after a restart.
- S5-AC5: The chat Agent answers using its tools, and the conversation is visible in the UI.
- S5-AC6: The simulator sends through the same handler, and the bot token never appears in logs.

**S6: Workflow builder.**
- S6-AC1: Workflows can be created and edited on the canvas, and a saved Workflow runs as drawn.
- S6-AC2: Conditions are built from the source Agent's Output Contract fields and route correctly.
- S6-AC3: Saving is blocked for a missing start, unreachable nodes, unknown fields, loops without limits, and nodes with no edge they can always take, with errors shown on the offending element.
- S6-AC4: A rejection loop sends feedback back and ends at `on_exhausted` when the limit is reached.

**S6b: Agent editor.** Agent CRUD and configuration from the UI (user stories 1-15).
- S6b-AC1: An Operator can create, edit (new version) and delete an Agent from the UI; deleting an Agent used by a Workflow is refused with the Workflow names shown.
- S6b-AC2: Every AgentSpec field is editable: role, system prompt, model + effort, Tool allowlist and denied tools, Output Contract (built-in or custom fields), limits, Interaction Rules, runtime profile, Skills, channels, conversation retention — and Side-effecting Tools are visibly marked "always needs approval" whatever the Interaction Rules say (story 6, decision C3).
- S6b-AC3: Invalid configurations are refused with field-level errors (server-side validation surfaced in the form).
- S6b-AC4: The editor shows the Agent's version history and which version each recent Run used.

**S7: Identity and roles.**
- S7-AC1: Only approvers can approve or reject.
- S7-AC2: A user can't approve an action from a Run they started.
- S7-AC3: Every Approval records who decided, when, and the action's hash.
- S7-AC4: The API and UI listen only on localhost. Only ingress is reachable through the tunnel.

**S8: Memory.**
- S8-AC1: Run Memory gives a Step the earlier Handoffs and feedback.
- S8-AC2: Conversation Memory is used in chat replies and expires by time and by count.
- S8-AC3: A fact an Agent proposes is never used before it is approved, and a rejected one is never used.
- S8-AC4: `/remember` from an allowlisted chat creates an active fact that later Runs use.
- S8-AC5: Expired memory never reaches a prompt.

**S9: Schedules.**
- S9-AC1: Interval, cron and once-after-delay schedules start Runs on time for Agents and Workflows.
- S9-AC2: Two workers and a restart never produce two Runs for the same fire time.
- S9-AC3: Fires missed during downtime are caught up once, or skipped, as configured.
- S9-AC4: The UI shows the next fire time and offers enable/disable and fire-now.

**S10: Skills.**
- S10-AC1: A Skill attached to an Agent is written to OpenCode and only that Agent can load it.
- S10-AC2: Saving is blocked when a Skill mentions a Tool its Agent can't use.
- S10-AC3: Loading a Skill appears in the Decision Trace, and Runs record Skill versions.

**S11: Templates and sandbox.**
- S11-AC1: Two templates (decline-spike triage, dev pipeline) can be loaded, changed and saved as Workflows.
- S11-AC2: Sandboxed Agents run in `opencode-sandbox`, which can't reach Postgres, the routing service or the tools.
- S11-AC3: A sandboxed artifact leaves the sandbox only through approval-gated `release_artifact`.
- S11-AC4: The README explains how to add a template and a channel.

**S12: Observability.**
- S12-AC1: One trace ID follows a Run across API, worker, gateway, tools and routing, and is stored on the Run.
- S12-AC2: Every log line is JSON with correlation IDs, and planted secrets are redacted.
- S12-AC3: `/metrics`, `/healthz` and `/readyz` work, and the ops panel shows queue depth, pending approvals, spend and model mode.
- S12-AC4: `make bench` reports p95 for status endpoints below 500 ms.

**S13: Full evaluation.**
- S13-AC1: At least 30 versioned Eval Cases across dev and test splits cover the agreed categories.
- S13-AC2: Six deterministic evaluators and the rubric judge run, and judge agreement against hand labels is reported.
- S13-AC3: Baseline and final reports and the model comparison are produced from Cassettes and reproduce offline.
- S13-AC4: On the test split, the deterministic pass rate is ≥90% and end-to-end success is ≥80% (measured once live recordings exist).

**S14: Documentation and delivery.**
- S14-AC1: The README covers setup, configuration, demo steps, and how to add a template or a channel.
- S14-AC2: ARCHITECTURE, THREAT_MODEL (inside ARCHITECTURE or as its own section), DEPLOY, RUNBOOK, TEST_PLAN, AI_USAGE, DECISIONS and the ADRs are complete and consistent with the code.
- S14-AC3: `.env.example` contains names only, and a secret scan of the repository is clean.
- S14-AC4: The video script covers every item the brief lists.
