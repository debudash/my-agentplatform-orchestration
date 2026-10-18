---
status: accepted
date: 2026-10-17
---

# Python 3.13 + FastAPI for the backend, despite Kotlin/Go being suggested

The Yuno brief suggests Kotlin or Go, requires a production-capable language with a standard build toolchain, and asks for the choice to be justified. We chose **Python 3.13, FastAPI and Pydantic v2, managed with `uv`**. Most of the grade comes from orchestration correctness and evaluation engineering. Pydantic defines the typed Run State, Handoffs and Output Contracts and produces the OpenAPI contract from the same classes. The eval and LLM tooling ecosystem is strongest in Python. The runtime boundary is HTTP, so the backend language doesn't affect the OpenCode integration.

## Considered options
- **Go.** The best concurrency story and a small deployable binary. But OpenAPI and validation need extra libraries, and most of the eval tooling would have to be written by hand.
- **Kotlin.** A strong type system and coroutines. Slower to build with (Gradle, JVM startup), and Ktor's OpenAPI support is weak.

## Consequences
- The orchestrator is a stateless service whose state is in Postgres. It could be ported to Go behind the same OpenAPI contract without touching the runtime, the gateway's wire format or the UI.
- `asyncio` covers the I/O-bound workload (model calls, HTTP tools, the database). Concurrency comes from processes and `SKIP LOCKED`, not threads.
