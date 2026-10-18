# Issue log

Every bug fixed in this project, newest last. The protocol is in [AGENTS.md](../AGENTS.md#bug-fix-protocol). IDs are `ISS-NNN`, and the regression test and the comment at the fix site carry the same ID.

| ID | Date | Slice | Symptom | Root cause | Fix | Test | Commit |
|---|---|---|---|---|---|---|---|
| ISS-001 | 2026-10-18 | S0 | ANTHROPIC_API_KEY reached every Python container | shared compose anchor loaded .env via env_file | per-service interpolated env; only gateway gets the model key | tests/unit/test_iss001_secret_scope.py | e300783 |
| ISS-002 | 2026-10-18 | S0 | Requests differing only in a nested stream/metadata field shared a cassette | volatile keys stripped at every depth | strip only top-level request keys | tests/unit/test_core_logic.py::test_iss002_* | 61671e7 |
| ISS-003 | 2026-10-18 | S9 | A write answered 201/204 was not yet visible to the next request (POST /schedules saw "unknown Agent" right after POST /agents) | FastAPI ends yield dependencies after the response by default, so `db` committed after the client had its answer | Every route uses `Depends(db, scope="function")` | `tests/unit/test_iss_003_commit_before_response.py` | fc6e720 |
| ISS-004 | 2026-10-18 | S5 | Two worker ticks could start two Runs and send two replies for one Telegram update | phase 1 locked the inbox row but never wrote to it; a tick whose read predated the other's commit saw no Run | `inbox_updates.run_id` (unique) written under the lock in the claiming transaction; rows re-read under the lock | tests/integration/test_s5_telegram.py::test_iss004_concurrent_ticks_start_one_run_per_update | 515cd46 |
| ISS-005 | 2026-10-18 | S5 | A reply whose send failed was stored but never delivered | sent once after commit; nothing tracked delivery | outbound ChannelMessages are an outbox: `delivered_at`/attempts, claimed with SKIP LOCKED, attempt committed before send, capped retries | tests/integration/test_s5_telegram.py::test_iss005_failed_send_is_retried_and_delivered_once | 5bb84fb |
| ISS-010 | 2026-10-18 | S6 | `verdict in ["reject", "maybe"]` saved, so an edge could silently never match | enum values were checked only for `==`/`!=` | `in` needs a non-empty list whose every value is in `enum_values`; reported on the edge | `tests/unit/test_s6_validation.py::test_iss010_*` | 7b26b9e |
| ISS-011 | 2026-10-18 | S6 | `confidence < "high"` and `proposed == "yes"` saved and then never matched | predicate values were never checked against the field type | number/length, boolean and text fields require a value of that type (`in`: a list of them) | `tests/unit/test_s6_validation.py::test_iss011_*` | a20f618 |
| ISS-012 | 2026-10-18 | S6 | A loop whose `on_exhausted` pointed back into the loop ran until `max_steps` | `on_exhausted` only had to exist | refuse an `on_exhausted` that reaches the loop edge's source through edges with no traversal limit | `tests/unit/test_s6_validation.py::test_iss012_*` | cc037da |
| ISS-013 | 2026-10-18 | S6 | `evidence_ids.length > 1` refused as "needs a number field" although the editor offers it | `_contract_field_type` returned `list` for `evidence_ids` before the `.length` check | resolve `evidence_ids` as a list field, then apply the `.length` rule | `tests/unit/test_s6_validation.py::test_iss013_*` | d71b1c9 |
| ISS-014 | 2026-10-18 | S6 | With the Reviewer dropped first, the unlimited-loop problem landed on the forward edge | the edge to blame was chosen by position in `nodes[]` (drop order) | report the back edge of a depth-first walk from the start | `tests/unit/test_s6_validation.py::test_iss014_*` | 2598c0e |
| ISS-008 | 2026-10-18 | S0 (found in S1) | `make test` on a fresh volume failed: migrate "Connect call failed ... 5432" while postgres was healthy | The postgres image runs init scripts on a socket-only temporary server, and socket `pg_isready` passed against it | Healthcheck uses `pg_isready -h 127.0.0.1`, so it waits for the real TCP listener | `tests/unit/test_iss_008_postgres_healthcheck.py` | 060582c |
| ISS-020 | 2026-10-18 | S0 (fixed in S1) | Invalid `submit_handoff` calls were never counted against `handoff_retries`; counting outside a lock let two calls in one turn race the limit | `submit_handoff` kept no per-Step count; the worker counted only prompts that ended without a Handoff | `tools/handoffs.decide` counts rejections and stores the Handoff under one Step row lock; `handoff_retries_exhausted` stops the Step | `tests/integration/test_iss_020_handoff_retries.py` | c23835c |
| ISS-021 | 2026-10-18 | S0 (fixed in S1) | Secrets in tool arguments or results were stored verbatim in `tool_calls` | `record` wrote args and result without `redact_obj`; only events were redacted | `record` redacts both | `tests/integration/test_iss_021_tool_call_redaction.py` | a81288c |
| ISS-022 | 2026-10-18 | S0 (fixed in S1) | The UI showed a started Run as queued | `claim_step` set the Run running without an event; the Run page ignored `step_started` | `claim_step` emits `run_started`; the pages reload on it and on `step_started` | `tests/integration/test_iss_022_run_started_event.py` | d9b0d3d |

## Open review findings (assigned)

Findings from `/code-review` that are being fixed inside a later slice instead of as standalone issues.

| Found in | Finding | Owner slice |
|---|---|---|
| S0 review | Tool-call cap refuses the tool but never ends the Run as `limit_exceeded:tool_calls`; final-status set (`tokens`, `step_timeout`) differs from the PRD wording | S3 |
| S0 review | Worker overwrites Step/Run after the watchdog took the Step over; step timeout clock starts after session creation; cancel reason loses "by" | S3 |
| S0 review | Invalid `submit_handoff` attempts are not counted against `handoff_retries` | S1 (S1-AC2): fixed as ISS-020 |
| S0 review | Refusal fallback call is not budget-checked; `Limits.daily_cost_usd` and `model_calls_per_minute` not enforced; scripted error-turn indexing and process-global error counter | S3 |
| S0 review | `make run` with no key and no cassettes: running an Agent from the UI fails with `cassette_miss` (S0-AC2 proven only in the test stack) | S4 (demo cassettes recorded with `make eval-record`) |
| S0 review | UI shows "running" late: `claim_step` emits no event; RunPage doesn't reload on `step_started` | S1 (UI) / S12: fixed as ISS-022 |
| S0 review | `ToolCall.args/result` stored without `redact_obj`; `group_by` typed `str`; raw `"running"` string in tools/context.py | S1 (tools): fixed as ISS-021 (redaction), plus refactor commits for `group_by` and `StepStatus` |
| S0 review | OpenAPI test compares paths only | S12 |
| S5 build | `api/app.py` `db` dependency commits after the response is sent (FastAPI's default for yield dependencies), so a client can read before a write endpoint's commit (seen as a race in the S5 triage test after `POST /workflows`). Fix: `Depends(db, scope="function")` on every route. S5's own routes already use it | S1 / S12 (owners of app.py) |
| S0 review | Runtime errors classified by substring; dataclasses at module boundaries; gateway attribution 4-tuple | S3 (refactor) |
