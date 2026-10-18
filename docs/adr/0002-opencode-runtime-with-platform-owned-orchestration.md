---
status: accepted
date: 2026-10-17
---

# OpenCode runs each Step; the platform owns orchestration

The PDF brief requires one of OpenClaw, OpenCode or Goose as the execution engine. We use **OpenCode in `serve` mode**, driven over HTTP by our orchestrator. Each Step is one fresh OpenCode session: the platform passes that Agent's system prompt, model and Tool allowlist on the call, and the Agent ends the Step by calling `submit_handoff` with a typed Handoff. The orchestrator, which is our code, owns the Workflow graph: which Agent runs next, edge conditions, feedback loops, limits, approvals and idempotency. Those are the guarantees we are graded on, so they live in code we can test directly, not inside someone else's runtime.

## Considered options
- **OpenCode** (chosen). Its REST and SSE server API accepts a per-call system prompt, model and tools. It has native MCP support and per-agent permissions, so approvals can be answered over HTTP. It supports native `SKILL.md` skills, a custom provider base URL (used by our model gateway), and an official Docker image, and it works on Windows.
- **Goose.** A good CLI with recipes and a scheduler. Headless runs have no external approval hook (that would mean writing a client for its agent protocol), its token and cost reporting is undocumented, and there's no official Docker image.
- **OpenClaw.** The richest built-ins: channels, cron and memory. But it's built around its own gateway, has no per-run system prompt override, and needs Node 24. Owning channels, scheduling and memory ourselves is what makes them verifiable.

## Consequences
- OpenCode's own concept of agents isn't used for collaboration. We use its agent definitions only to scope Skills and permissions per Agent.
- One session per Step means no hidden conversation state: everything an Agent knows comes from the typed Run State, Memory and its tools.
- Only `src/yuno/runtime/` knows OpenCode exists, so another runtime means rewriting one adapter.
- OpenCode's built-in `bash`, `edit` and `write` tools are turned off except for sandboxed Agents, which run in a separate, network-isolated OpenCode container.
