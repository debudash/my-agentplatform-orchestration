---
status: accepted
date: 2026-10-17
---

# Postgres is the only state store, and also the queue and event bus

All configuration, Runs, the Event Log, approvals, memory, schedules and the Telegram inbox live in **one Postgres server in docker compose**. The platform uses three databases: `platform`, `platform_test` and `routing`. Postgres also does the work a queue and an event bus would otherwise do:
- `FOR UPDATE SKIP LOCKED` lets workers claim Steps, approved actions, inbox updates and due schedules;
- unique constraints make scheduling and inbox processing idempotent;
- `LISTEN/NOTIFY` feeds the SSE stream to the UI;
- `jsonb` stores the typed Run State.

## Considered options
- **SQLite.** The simplest setup and runs tests with no services, but it has a single writer and no `SKIP LOCKED` or `LISTEN/NOTIFY`, so it can't test the concurrency guarantees.
- **Postgres plus Redis or a message broker.** Another service to run, and a second source of truth whose exactly-once behaviour would need its own proof.

## Consequences
- `make test` and `make eval` start the compose Postgres themselves. Docker is a prerequisite.
- In production this becomes RDS, with SQS for the inbox if throughput requires it (see DEPLOY.md).
