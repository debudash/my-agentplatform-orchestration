# Yuno Agent Platform

A platform where people configure AI agents without code and connect them into workflows that run real tools, cooperate, and pause for human approval before risky actions.

## Configuration

**Agent**:
A configured AI worker: a role, instructions, model, allowed Tools, limits, schedules, memory and channels.
_Avoid_: Bot, assistant

**Workflow**:
A graph of Agents that defines who works in what order, with conditions and feedback loops between them.
_Avoid_: Pipeline, flow

**Workflow Template**:
A ready-made Workflow that a user can load, change and save as their own.
_Avoid_: Preset, example

**Skill**:
A named, versioned, step-by-step procedure that tells an Agent how to combine its Tools for a recurring job. An Agent loads it when needed.
_Avoid_: Recipe, playbook, macro

**Output Contract**:
The typed shape of the Handoff an Agent must submit to finish its Step. Workflow conditions are written against its fields.
_Avoid_: Output schema, response format

## Execution

**Run**:
One execution of a Workflow, from its trigger to a final status.
_Avoid_: Task, job, execution

**Step**:
One Agent's turn within a Run.
_Avoid_: Turn, iteration

**Run State**:
The shared, typed record of a Run that every Agent in it reads and writes.
_Avoid_: Blackboard, context

**Handoff**:
A typed message from one Agent to the next within a Run, also appended to the Run State.
_Avoid_: Agent message, inter-agent message

**Decision Trace**:
The record of what happened in a Run and why: tool calls, Handoffs with evidence-cited rationale, routing decisions, approvals, and the limits that were hit. It never contains the model's own reasoning.
_Avoid_: Reasoning trace, chain-of-thought, thoughts

**Event Log**:
The platform's own timestamped record of what happened during a Run, streamed live to the UI.
_Avoid_: Logs (unqualified), agent logs

**Schedule**:
A rule that starts Runs of an Agent or a Workflow by itself: on an interval, on a cron expression in a timezone, or once at a time or after a delay.
_Avoid_: Job, cron job, timer

**Fire Time**:
The instant a Schedule is due to start a Run. Each Fire Time starts at most one Run, whatever the number of workers or restarts.
_Avoid_: Tick, trigger time

**Channel Message**:
A message exchanged between a human and an Agent over an external messaging channel such as Telegram.
_Avoid_: Chat message, message (unqualified)

## Safety

**Side-effecting Tool**:
A Tool that changes something outside the platform. It always requires approval, whatever an Agent's Interaction Rules say.
_Avoid_: Write tool, risky tool

**Proposed Action**:
A side effect an Agent has asked for, frozen with its exact arguments, that does nothing until a human approves it.
_Avoid_: Pending call, request

**Approval**:
A human's recorded decision to approve or reject one Proposed Action. Only an approved Proposed Action is ever carried out, exactly as it was proposed.
_Avoid_: Sign-off, confirmation

**Interaction Rule**:
A per-Agent setting for which non-side-effecting Tools it may use without asking a human.
_Avoid_: Permission, policy

**Artifact**:
A text file a sandboxed Agent staged for review. It leaves the sandbox only when an Approval releases exactly its hashed content; the platform never executes it.
_Avoid_: Output file, build, deliverable

## Payments (demo domain)

**Provider**:
A payment processor or acquirer that a Merchant's transactions are routed to.
_Avoid_: Processor, PSP, gateway

**Merchant**:
A business whose payments are processed through the platform.

**Decline Spike**:
A sustained rise in a Provider's or Merchant's decline rate well above its baseline.
_Avoid_: Outage, incident

**Routing Change**:
Moving some or all of a Merchant's traffic from one Provider to another. It is always a Side-effecting Tool action.
_Avoid_: Failover, reroute

## Evaluation

**Eval Case**:
One versioned test scenario: seeded data, a Planted Fault, an input, and the expected result, assigned to the `dev` or `test` split.
_Avoid_: Test case, sample

**Planted Fault**:
The condition deliberately seeded into an Eval Case's data that the agents must find or correctly ignore.
_Avoid_: Bug, scenario

**Cassette**:
A recorded set of real model requests and responses, replayed so that evaluation is deterministic and needs no network.
_Avoid_: Mock, fixture, snapshot

## Memory

**Run Memory**:
Facts that live only as long as one Run.

**Conversation Memory**:
What an Agent remembers from one channel conversation: the last exchanges inside a time window, both set per Agent. The history itself is kept; the window limits only what reaches a prompt.

**Agent Memory**:
Long-lived facts and preferences an Agent keeps across Runs and conversations. By default they never expire.
_Avoid_: Long-term memory, knowledge

**Pending Memory**:
An Agent Memory fact that an Agent proposed. It is never used in a prompt until a human approves it. Facts a human adds directly are never pending.
_Avoid_: Draft memory, suggestion
