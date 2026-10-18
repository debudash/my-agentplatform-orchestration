# Users

Who uses the platform, what each user is trying to get done, and which parts of the product serve them. User stories in the [PRD](PRD.md) are written from these perspectives.

## Operator: "Ana", payments operations analyst
- **Context:** watches authorisation and decline rates across Providers and Merchants. Configures the agents that do the first pass of every investigation.
- **Goals:** spot Decline Spikes early, find the cause quickly, and change agent behaviour without filing an engineering ticket.
- **Frustrations:** dashboards show *that* something is wrong but not *why*. Scripts break when the question changes slightly. Free-text AI output can't be checked.
- **Uses:** Agent editor, Workflow builder, Templates, Runs and live monitoring, Decision Trace, schedules, memory editor, ops panel.
- **Can:** create and edit Agents, Workflows, Skills and schedules; start and cancel Runs; approve Pending Memories. **Cannot:** approve Proposed Actions.

## Approver: "Ben", risk and operations lead
- **Context:** accountable for any change to live payment routing.
- **Goals:** approve the right changes quickly, refuse unsupported ones, and keep an audit trail that stands up afterwards.
- **Frustrations:** being asked to approve without evidence. Not knowing whether an approved change was applied once, twice or not at all.
- **Uses:** approvals queue, Proposed Action detail with evidence links, Run history.
- **Can:** approve or reject Proposed Actions in Runs he did not start. Every decision is recorded with his identity and the hash of the action.

## Channel User: on-call engineer on Telegram
- **Context:** away from a desk, on a phone, needs an answer now.
- **Goals:** ask "how is provider B doing?" and get real numbers; start a triage; tell the agent something worth remembering.
- **Uses:** Telegram chat with the platform's chat Agent, `/remember`, Run notifications.
- **Limits:** must be on the chat-ID allowlist. Can't approve anything from chat.

## Extender: platform engineer
- **Context:** adds new Tools, Workflow Templates or messaging channels.
- **Goals:** extend the platform without touching orchestration code.
- **Uses:** template data files, the channel adapter interface, the runtime adapter, the MCP tool server, `AGENTS.md`, the OpenAPI contract.

## Reviewer: evaluator of this submission
- **Context:** clones the repository with no access to the author's accounts.
- **Goals:** run it in one command, check the requirements, reproduce the eval numbers, and judge the architecture and trade-offs.
- **Uses:** `make run`, `make test`, `make eval`, `make bench`, README, ARCHITECTURE, DECISIONS, ADRs, eval reports, the channel simulator.

## Agent: an AI worker inside the platform
Not a person, but a user of the platform's interfaces. It sees only its own instructions, its slice of the Run State, its Tools and its approved memory. It can propose, but not perform, side effects or long-lived memories.
