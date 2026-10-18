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
| ISS-030 | 2026-10-18 | S2 | An action approved just before its Run was cancelled, or next to a sibling that expired, still reached routing | the executor claimed by action status alone; `finish_run` left pending/approved actions open | `finish_run` moves the Run's pending/approved actions to `cancelled` (`expired` for approval_expired) in its transaction; `claim()` requires the Run to be `awaiting_approval` | `tests/integration/test_s2_issues.py::test_iss030_*` | aa3e112 |
| ISS-031 | 2026-10-18 | S2 | A duplicate routing request in flight with the same key got 422 (split drained) instead of the original change | the key was looked up before the transaction; the duplicate validated against the drained split | advisory lock on the key and lookup inside the transaction, before the split is checked | `tests/integration/test_s2_issues.py::test_s2_ac4_iss031_*` | 435a541 |
| ISS-032 | 2026-10-18 | S2 | An executor whose lease lapsed mid-call overwrote the result of the executor that re-claimed | no lease renewal in flight; writes after the call were by action id only | `claim_token` set per claim; lease renewed every lease/3 during the call; every later write conditional on status `executing` and the token | `tests/integration/test_s2_issues.py::test_s2_ac4_iss032_*` | 1e48d2c |
| ISS-033 | 2026-10-18 | S2 | A decision applied to whatever the action held, not what the approver was shown | `DecisionIn` had no hash; the API copied the action's current hash | `DecisionIn.args_hash` is required; 409 if it differs; the UI sends the hash it displayed | `tests/integration/test_s2_issues.py::test_iss033_*` | 79ffa3f |
| ISS-034 | 2026-10-18 | S2 | Re-proposing a rejected change in a later Step returned the stale action as pending, and the Run completed undecided | idempotency key was sha256(run:args_hash) | key is sha256(run:step:args_hash); arguments already rejected in the Run are refused with the approver's reason | `tests/integration/test_s2_issues.py::test_iss034_*` | a69708c |

## Open review findings (assigned)

Findings from `/code-review` that are being fixed inside a later slice instead of as standalone issues.

| Found in | Finding | Owner slice |
|---|---|---|
| S0 review | Tool-call cap refuses the tool but never ends the Run as `limit_exceeded:tool_calls`; final-status set (`tokens`, `step_timeout`) differs from the PRD wording | S3 |
| S0 review | Worker overwrites Step/Run after the watchdog took the Step over; step timeout clock starts after session creation; cancel reason loses "by" | S3 |
| S0 review | Invalid `submit_handoff` attempts are not counted against `handoff_retries` | S1 (S1-AC2) |
| S0 review | Refusal fallback call is not budget-checked; `Limits.daily_cost_usd` and `model_calls_per_minute` not enforced; scripted error-turn indexing and process-global error counter | S3 |
| S0 review | `make run` with no key and no cassettes: running an Agent from the UI fails with `cassette_miss` (S0-AC2 proven only in the test stack) | S4 (demo cassettes recorded with `make eval-record`) |
| S0 review | UI shows "running" late: `claim_step` emits no event; RunPage doesn't reload on `step_started` | S1 (UI) / S12 |
| S0 review | `ToolCall.args/result` stored without `redact_obj`; `group_by` typed `str`; raw `"running"` string in tools/context.py | S1 (tools) |
| S0 review | OpenAPI test compares paths only | S12 |
| S5 build | `api/app.py` `db` dependency commits after the response is sent (FastAPI's default for yield dependencies), so a client can read before a write endpoint's commit (seen as a race in the S5 triage test after `POST /workflows`). Fix: `Depends(db, scope="function")` on every route. S5's own routes already use it | S1 / S12 (owners of app.py) |
| S0 review | Runtime errors classified by substring; dataclasses at module boundaries; gateway attribution 4-tuple | S3 (refactor) |
| S2 review | The watchdog must exclude time spent in `awaiting_approval` (`RunState.approval_wait_seconds`, A18) from the wall-clock limit, as `engine.limit_breach` does | S3 |
