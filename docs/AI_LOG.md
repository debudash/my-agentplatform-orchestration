# AI log

An append-only record of every AI agent action in this repository. Hooks append the **auto** entries (when a sub-agent finishes and after each commit). The **summary** entries are written at the end of each slice. The narrative for reviewers is in [AI_USAGE.md](AI_USAGE.md).

| Time (UTC) | Kind | Agent | Slice | What | Ref |
|---|---|---|---|---|---|
| 2026-10-17 | summary | Claude Code (Opus 5.5), main session | design | Design interview: about 50 decisions recorded in DECISIONS.md; GLOSSARY, ADR 0001, PRD, USERS, AGENTS, AI_USAGE written | — |
| 2026-10-17 | auto | research sub-agent | design | Compared OpenCode, Goose and OpenClaw against primary docs, recommended OpenCode | — |
| 2026-10-17 | auto | research sub-agent | design | Confirmed OpenCode supports SKILL.md skills with per-agent permissions | — |
| 2026-10-17 | auto | research sub-agent | design | Checked Railway networking, egress and sandbox limits; found no network isolation | — |
| 2026-10-18 05:48 | auto | general-purpose | main | sub-agent finished | af11e5bd0d592b769 |
| 2026-10-18 05:50 | auto | general-purpose | main | sub-agent finished | a72534b41fdd058a1 |
| 2026-10-18 05:51 | auto | commit | main | Scope secrets to the services that use them (3 files) | e300783 |
| 2026-10-18 05:52 | auto | commit | main | Scope secrets to the services that use them (3 files) | e300783 |
| 2026-10-18 05:52 | auto | commit | main | Ignore volatile request keys only at the top level of cassette keys (2 files) | 61671e7 |
| 2026-10-18 06:10 | summary | Claude Code (Opus 5.5), main session | S0 | Built tracer bullet (15 tests green, clean-clone passed). /code-review: Standards 5 hard + judgement calls, Spec 5 missing + 5 wrong. Fixed ISS-001 (secret scope) and ISS-002 (cassette keys); remaining findings assigned to S1/S3/S4/S12 in ISSUE_LOG | 1a9231e..61671e7 |
| 2026-10-18 05:52 | auto | commit | main | Log S0 review findings, AI log hooks and helper scripts (4 files) | 4426cd4 |
| 2026-10-18 06:06 | auto | commit | main | Log S0 review findings, AI log hooks and helper scripts (4 files) | 4426cd4 |
| 2026-10-18 06:11 | auto | commit | main | Log S0 review findings, AI log hooks and helper scripts (4 files) | 4426cd4 |
| 2026-10-18 06:14 | auto | commit | main | Log S0 review findings, AI log hooks and helper scripts (4 files) | 4426cd4 |
| 2026-10-18 06:17 | auto | commit | main | Log S0 review findings, AI log hooks and helper scripts (4 files) | 4426cd4 |
| 2026-10-18 06:19 | auto | commit | main | Log S0 review findings, AI log hooks and helper scripts (4 files) | 4426cd4 |
| 2026-10-18 06:19 | auto | general-purpose | main | sub-agent finished | a26ca79586b521a1d |
| 2026-10-18 06:20 | auto | general-purpose | main | sub-agent finished | ad0614c637be69531 |
| 2026-10-18 06:20 | auto | commit | main | Untrack tsbuildinfo; record hook-written AI log entries (3 files) | 8108309 |
| 2026-10-18 06:21 | auto | general-purpose | main | sub-agent finished | a213bc198454f1fcd |
| 2026-10-18 06:21 | auto | general-purpose | main | sub-agent finished | aadc98c9cbe17b679 |
| 2026-10-18 06:21 | auto | commit | main | Correct integration-test isolation rule: unique data and cleanup, not rollback (3 files) | 6330069 |
| 2026-10-18 06:22 | auto | commit | main | Correct integration-test isolation rule: unique data and cleanup, not rollback (3 files) | 6330069 |
| 2026-10-18 06:22 | auto | general-purpose | main | sub-agent finished | a6ac1e1aa9a8c743a |
| 2026-10-18 06:23 | auto | commit | main | Correct integration-test isolation rule: unique data and cleanup, not rollback (3 files) | 6330069 |
| 2026-10-18 06:23 | auto | commit | main | Decide: chat starts Workflows only on an explicit /triage command (2 files) | 81fab6e |
| 2026-10-18 06:24 | auto | commit | main | Decide: chat starts Workflows only on an explicit /triage command (2 files) | 81fab6e |
| 2026-10-18 06:27 | auto | commit | main | Decide: chat starts Workflows only on an explicit /triage command (2 files) | 81fab6e |
| 2026-10-18 06:30 | auto | commit | main | Decide: chat starts Workflows only on an explicit /triage command (2 files) | 81fab6e |
| 2026-10-18 06:31 | auto | commit | main | Decide: chat starts Workflows only on an explicit /triage command (2 files) | 81fab6e |
| 2026-10-18 06:31 | auto | general-purpose | main | sub-agent finished | a26ca79586b521a1d |
| 2026-10-18 | summary | Claude Code (Opus 5.5), S9 builder sub-agent | S9 | Built Schedules test-first: pure fire-time arithmetic (interval, cron with timezone/DST, once/delay), a SKIP LOCKED worker tick that creates each fire time's Run once under the unique key (savepoint), catch-up once/skip, schedules API (CRUD, enable/disable, fire-now) and Schedules page. The first integration run exposed ISS-003 (API committed after responding), fixed and logged. Added tzdata so zones resolve on Windows hosts. `/code-review` not yet run | dc57fd4..HEAD |
| 2026-10-18 | summary | Claude Code (Opus 5.5), S9 builder sub-agent | S9 | Review fixes: rebased on main and renumbered the commit-before-response issue to ISS-003; per-schedule savepoint with catch-all; deleted target disables; skip decided by lag past a grace; narrowed IntegrityError; plain-language cron cadence; PUT keeps next fire; guarded descriptions; UI edit and JSON input; tests clean up their schedules; Schedule and Fire Time in GLOSSARY | 6a9c1cc..HEAD |
| 2026-10-18 06:32 | auto | commit | main | Record hook-written AI log entries (1 files) | 6bf019e |
| 2026-10-18 06:32 | auto | commit | main | Merge slice S9: schedules (reviewed) (2 files) | 7a31575 |
| 2026-10-18 06:33 | auto | commit | main | Merge slice S9: schedules (reviewed) (2 files) | 7a31575 |
| 2026-10-18 06:35 | auto | commit | main | Merge slice S9: schedules (reviewed) (2 files) | 7a31575 |
| 2026-10-18 06:41 | auto | commit | main | Merge slice S9: schedules (reviewed) (2 files) | 7a31575 |
| 2026-10-18 06:41 | auto | commit | main | Merge slice S9: schedules (reviewed) (2 files) | 7a31575 |
| 2026-10-18 06:42 | auto | commit | main | Merge slice S9: schedules (reviewed) (2 files) | 7a31575 |
| 2026-10-18 06:42 | auto | general-purpose | main | sub-agent finished | a6814becbddc85e25 |
| 2026-10-18 06:43 | auto | commit | main | Merge slice S9: schedules (reviewed) (2 files) | 7a31575 |
| 2026-10-18 06:43 | auto | commit | main | Merge slice S9: schedules (reviewed) (2 files) | 7a31575 |
| 2026-10-18 06:44 | auto | commit | main | Merge slice S9: schedules (reviewed) (2 files) | 7a31575 |
| 2026-10-18 06:44 | auto | commit | main | Merge slice S9: schedules (reviewed) (2 files) | 7a31575 |
| 2026-10-18 06:44 | auto | commit | main | Merge slice S9: schedules (reviewed) (2 files) | 7a31575 |
| 2026-10-18 06:44 | auto | commit | main | Merge slice S9: schedules (reviewed) (2 files) | 7a31575 |
| 2026-10-18 06:45 | auto | commit | main | Merge slice S9: schedules (reviewed) (2 files) | 7a31575 |
| 2026-10-18 06:45 | auto | commit | main | Merge slice S9: schedules (reviewed) (2 files) | 7a31575 |
| 2026-10-18 06:45 | auto | commit | main | Merge slice S9: schedules (reviewed) (2 files) | 7a31575 |
| 2026-10-18 06:46 | auto | commit | main | Merge slice S9: schedules (reviewed) (2 files) | 7a31575 |
| 2026-10-18 06:46 | auto | commit | main | Merge slice S9: schedules (reviewed) (2 files) | 7a31575 |
| 2026-10-18 06:54 | auto | commit | main | Merge slice S9: schedules (reviewed) (2 files) | 7a31575 |
| 2026-10-18 06:56 | auto | commit | main | Merge slice S9: schedules (reviewed) (2 files) | 7a31575 |
| 2026-10-18 06:57 | auto | commit | main | Merge slice S9: schedules (reviewed) (2 files) | 7a31575 |
| 2026-10-18 06:57 | auto | general-purpose | main | sub-agent finished | ad0614c637be69531 |
| 2026-10-18 | summary | Claude Code (Opus 5.5), S5 builder sub-agent | S5 | Built the Telegram channel test-first: ChannelAdapter protocol, Telegram and simulator adapters, ingress (secret → allowlist → rate limit → inbox commit → 200), two-phase inbox processor, register script, channels API, Channels page, and a Telegram stub for tests. 9 integration and 4 unit S5 tests pass. One defect found while going green: the simulator route acknowledged before its session committed (the FastAPI yield dependency commits after the response). Fixed with an explicit commit before returning. /code-review not yet run | f29c53c.. |
| 2026-10-18 | summary | Claude Code (Opus 5.5), S5 builder sub-agent | S5 | Addressed the S5 /code-review. Fixed ISS-004 (double Run under concurrent ticks) and ISS-005 (lost reply on a failed send, now an outbox with retries). Removed a duplicated settings block. Design changes from the integrator: /triage-only Workflow starts (A17), chat notifications for awaiting_approval and finish (story 55), an AC4 test that stages a real processor crash, the yuno_ingress least-privilege role, a ChannelAdapter protocol without downcasts, and doc updates. Migration 0002_s5_channel_inbox | d0fb1a1.. |
| 2026-10-18 06:58 | auto | commit | main | Record hook-written AI log entries (1 files) | cb574ab |
| 2026-10-18 06:58 | auto | commit | main | Record hook-written AI log entries (1 files) | cb574ab |
| 2026-10-18 06:58 | auto | commit | main | Record hook-written AI log entries (1 files) | cb574ab |
| 2026-10-18 06:58 | auto | general-purpose | main | sub-agent finished | a6814becbddc85e25 |
| 2026-10-18 06:59 | auto | commit | main | Merge slice S5: Telegram channel (reviewed) (11 files) | d129a78 |
| 2026-10-18 07:02 | auto | general-purpose | main | sub-agent finished | adc5b9e23bf3a4ca6 |
| 2026-10-18 07:03 | auto | commit | main | Merge slice S5: Telegram channel (reviewed) (11 files) | d129a78 |
| 2026-10-18 07:05 | auto | commit | main | Merge slice S5: Telegram channel (reviewed) (11 files) | d129a78 |
| 2026-10-18 07:05 | auto | commit | main | Merge slice S5: Telegram channel (reviewed) (11 files) | d129a78 |
| 2026-10-18 07:05 | auto | commit | main | Record hook-written AI log entries (1 files) | 6e999a8 |
| 2026-10-18 07:11 | auto | commit | main | Record hook-written AI log entries (1 files) | 6e999a8 |
| 2026-10-18 07:11 | auto | general-purpose | main | sub-agent finished | a0ebe31975aceb102 |
| 2026-10-18 07:14 | auto | general-purpose | main | sub-agent finished | ae7df60870faf7811 |
| 2026-10-18 07:14 | auto | commit | main | Record hook-written AI log entries (1 files) | 6e999a8 |
| 2026-10-18 07:15 | auto | commit | main | Record hook-written AI log entries (1 files) | 6e999a8 |
| 2026-10-18 07:15 | auto | commit | main | Record hook-written AI log entries (1 files) | 6e999a8 |
| 2026-10-18 07:16 | auto | commit | main | Record hook-written AI log entries (1 files) | 6e999a8 |
| 2026-10-18 07:18 | auto | commit | main | Record hook-written AI log entries (1 files) | 6e999a8 |
| 2026-10-18 07:22 | auto | general-purpose | main | sub-agent finished | a6814becbddc85e25 |
| 2026-10-18 07:24 | auto | commit | main | Record hook-written AI log entries (1 files) | 6e999a8 |
| 2026-10-18 07:25 | auto | commit | main | Record hook-written AI log entries (1 files) | 6e999a8 |
| 2026-10-18 07:25 | auto | commit | main | Record hook-written AI log entries (1 files) | 6e999a8 |
| 2026-10-18 07:25 | auto | commit | main | Record hook-written AI log entries (1 files) | 6e999a8 |
| 2026-10-18 07:28 | auto | commit | main | Record hook-written AI log entries (1 files) | 6e999a8 |
| 2026-10-18 07:30 | auto | commit | main | Record hook-written AI log entries (1 files) | 6e999a8 |
| 2026-10-18 07:30 | auto | commit | main | Record hook-written AI log entries (1 files) | 6e999a8 |
| 2026-10-18 07:30 | auto | general-purpose | main | sub-agent finished | ac9fe34ae420a6039 |
| 2026-10-18 07:30 | auto | commit | main | Record hook-written AI log entries (1 files) | 6e999a8 |
| 2026-10-18 07:37 | auto | commit | main | Record hook-written AI log entries (1 files) | 6e999a8 |
| 2026-10-18 07:37 | auto | commit | main | Record hook-written AI log entries (1 files) | 6e999a8 |
| 2026-10-18 07:38 | auto | commit | main | Record hook-written AI log entries (1 files) | 6e999a8 |
| 2026-10-18 07:38 | auto | commit | main | Record hook-written AI log entries (1 files) | 6e999a8 |
| 2026-10-18 07:38 | auto | commit | main | Record hook-written AI log entries (1 files) | 6e999a8 |
| 2026-10-18 07:38 | auto | commit | main | Record hook-written AI log entries (1 files) | 6e999a8 |
| 2026-10-18 07:39 | auto | commit | main | Record hook-written AI log entries (1 files) | 6e999a8 |
| 2026-10-18 07:39 | auto | commit | main | Record hook-written AI log entries (1 files) | 6e999a8 |
| 2026-10-18 07:40 | auto | commit | main | Record hook-written AI log entries (1 files) | 6e999a8 |
| 2026-10-18 07:41 | auto | general-purpose | main | sub-agent finished | a0ebe31975aceb102 |
| 2026-10-18 | summary | Claude Code (Opus 5.5), S6 builder sub-agent | S6 | Built the Workflow builder test-first: per-kind S6-AC3 validation tests (each problem on its element), integration tests for canvas save/edit/run, a contract-field branch both ways, a refused save, and a rejection loop ending at on_exhausted. Writing the tests found ISS-010 (enum `in` values unchecked), ISS-011 (predicate values unchecked against field type) and ISS-012 (on_exhausted pointing back into the loop), each fixed and logged. Added `GET /contracts` and `GET /workflows/{id}/versions`, and the React Flow editor (palette, edges, typed condition builder, loop limits, Workflow limits, debounced live validation with problems on elements, Save gated on validity, Run). `/code-review` not yet run; the editor was type-checked and built, not exercised in a browser | 7a31575..HEAD |
| 2026-10-18 | summary | Claude Code (Opus 5.5), S6 builder sub-agent | S6 | Built the Workflow builder test-first (rebased on the S5 merge): per-kind S6-AC3 validation tests (each problem on its element), integration tests for canvas save/edit/run, a contract-field branch both ways, a refused save, and a rejection loop ending at on_exhausted. Writing the tests found ISS-010 (enum `in` values unchecked), ISS-011 (predicate values unchecked against field type) and ISS-012 (on_exhausted pointing back into the loop), each fixed and logged. Added `GET /contracts` and `GET /workflows/{id}/versions`, and the React Flow editor (palette, edges, typed condition builder, loop limits, Workflow limits, debounced live validation with problems on elements, Save gated on validity, Run). `/code-review` not yet run; the editor was type-checked, built, and smoke-tested in headless Chrome against a mocked API using the real validator (add nodes, connect, loop condition and limit, save, drag, save v2) | d129a78..HEAD |
| 2026-10-18 | summary | Claude Code (Opus 5.5), S6 builder sub-agent | S6 | Review fixes: ISS-013 (evidence_ids.length refused) and ISS-014 (unlimited loop blamed by node order, now the DFS back edge), each with the red test committed before the fix; one operator table (OPERATORS_BY_TYPE) enforced by validation and served by GET /contracts, read by the editor; versions route moved into app.py; enum lookup de-duplicated; graph.ts owns nodeTitle/DRAG_TYPE/elementId/backEdgeIds; useWorkflowEditor hook; shared run.ts; confirm before default discards a condition; Run input JSON in the editor | main..HEAD |
| 2026-10-18 07:41 | auto | commit | main | Merge slice S6: workflow builder (reviewed) (1 files) | 571fe01 |
| 2026-10-18 07:44 | auto | commit | main | Merge slice S6: workflow builder (reviewed) (1 files) | 571fe01 |
| 2026-10-18 07:45 | auto | commit | main | Merge slice S6: workflow builder (reviewed) (1 files) | 571fe01 |
| 2026-10-18 07:45 | auto | commit | main | Merge slice S6: workflow builder (reviewed) (1 files) | 571fe01 |
| 2026-10-18 07:45 | auto | commit | main | Merge slice S6: workflow builder (reviewed) (1 files) | 571fe01 |
| 2026-10-18 07:45 | auto | commit | main | Merge slice S6: workflow builder (reviewed) (1 files) | 571fe01 |
| 2026-10-18 07:46 | auto | commit | main | Merge slice S6: workflow builder (reviewed) (1 files) | 571fe01 |
| 2026-10-18 07:46 | auto | commit | main | Merge slice S6: workflow builder (reviewed) (1 files) | 571fe01 |
| 2026-10-18 07:46 | auto | commit | main | Merge slice S6: workflow builder (reviewed) (1 files) | 571fe01 |
| 2026-10-18 07:46 | auto | general-purpose | main | sub-agent finished | a6814becbddc85e25 |
| 2026-10-18 07:46 | auto | general-purpose | main | sub-agent finished | ac9fe34ae420a6039 |
| 2026-10-18 07:50 | auto | general-purpose | main | sub-agent finished | ad974d2ab9a37abd0 |
| 2026-10-18 07:52 | auto | general-purpose | main | sub-agent finished | ad91b70c92b7d5a00 |
| 2026-10-18 07:54 | auto | commit | main | Record hook-written AI log entries (1 files) | 445e534 |
| 2026-10-18 07:55 | auto | commit | main | Record hook-written AI log entries (1 files) | 445e534 |
| 2026-10-18 07:55 | auto | general-purpose | main | sub-agent finished | aebf418f2193f67d9 |
| 2026-10-18 07:56 | auto | commit | main | Record hook-written AI log entries (1 files) | 445e534 |
| 2026-10-18 07:56 | auto | commit | main | Record hook-written AI log entries (1 files) | 445e534 |
| 2026-10-18 07:57 | auto | commit | main | Record hook-written AI log entries (1 files) | 445e534 |
| 2026-10-18 07:58 | auto | commit | main | Record hook-written AI log entries (1 files) | 445e534 |
| 2026-10-18 08:01 | auto | commit | main | Record hook-written AI log entries (1 files) | 445e534 |
| 2026-10-18 08:03 | auto | commit | main | Record hook-written AI log entries (1 files) | 445e534 |
| 2026-10-18 08:06 | auto | commit | main | Record hook-written AI log entries (1 files) | 445e534 |
| 2026-10-18 08:08 | auto | commit | main | Record hook-written AI log entries (1 files) | 445e534 |
| 2026-10-18 08:08 | auto | commit | main | Record hook-written AI log entries (1 files) | 445e534 |
| 2026-10-18 08:08 | auto | commit | main | Record hook-written AI log entries (1 files) | 445e534 |
| 2026-10-18 08:09 | auto | commit | main | Record hook-written AI log entries (1 files) | 445e534 |
| 2026-10-18 08:11 | auto | general-purpose | main | sub-agent finished | a6814becbddc85e25 |
| 2026-10-18 08:17 | auto | commit | main | Record hook-written AI log entries (1 files) | 445e534 |
| 2026-10-18 08:19 | auto | commit | main | Record hook-written AI log entries (1 files) | 445e534 |
| 2026-10-18 08:20 | auto | commit | main | Record hook-written AI log entries (1 files) | 445e534 |
| 2026-10-18 08:21 | auto | commit | main | Record hook-written AI log entries (1 files) | 445e534 |
| 2026-10-18 08:22 | auto | commit | main | Record hook-written AI log entries (1 files) | 445e534 |
| 2026-10-18 08:22 | auto | commit | main | Record hook-written AI log entries (1 files) | 445e534 |
| 2026-10-18 08:24 | auto | commit | main | Record hook-written AI log entries (1 files) | 445e534 |
| 2026-10-18 08:25 | auto | commit | main | Record hook-written AI log entries (1 files) | 445e534 |
| 2026-10-18 08:26 | auto | commit | main | Record hook-written AI log entries (1 files) | 445e534 |
| 2026-10-18 08:27 | auto | commit | main | Record hook-written AI log entries (1 files) | 445e534 |
| 2026-10-18 08:28 | auto | commit | main | Record hook-written AI log entries (1 files) | 445e534 |
| 2026-10-18 08:29 | auto | commit | main | Record hook-written AI log entries (1 files) | 445e534 |
| 2026-10-18 08:30 | auto | commit | main | Record hook-written AI log entries (1 files) | 445e534 |
| 2026-10-18 08:31 | auto | commit | main | Record hook-written AI log entries (1 files) | 445e534 |
| 2026-10-18 08:31 | auto | commit | main | Record hook-written AI log entries (1 files) | 445e534 |
| 2026-10-18 08:32 | auto | commit | main | Record hook-written AI log entries (1 files) | 445e534 |
| 2026-10-18 08:32 | auto | general-purpose | main | sub-agent finished | ac9fe34ae420a6039 |
| 2026-10-18 08:40 | auto | commit | main | Record hook-written AI log entries (1 files) | 445e534 |
| 2026-10-18 08:44 | auto | commit | main | Record hook-written AI log entries (1 files) | 445e534 |
| 2026-10-18 08:49 | auto | commit | main | Record hook-written AI log entries (1 files) | 445e534 |
| 2026-10-18 08:51 | auto | commit | main | Record hook-written AI log entries (1 files) | 445e534 |
| 2026-10-18 08:56 | auto | general-purpose | main | sub-agent finished | a6814becbddc85e25 |
| 2026-10-18 09:03 | auto | general-purpose | main | sub-agent finished | ac9fe34ae420a6039 |
| 2026-10-18 09:07 | auto | commit | main | Record hook-written AI log entries (1 files) | 445e534 |
| 2026-10-18 09:07 | auto | commit | main | Record hook-written AI log entries (1 files) | 445e534 |
| 2026-10-18 09:08 | auto | general-purpose | main | sub-agent finished | a6814becbddc85e25 |
| 2026-10-18 | summary | builder sub-agent (Opus 5.5) | S1 | Built Analyst → Reviewer with typed Handoffs: grounding at submit (cited and in-text evidence IDs, requires_evidence), handoff retry limit under a Step row lock, provider-sandbox and get_provider_status (titles and notes untrusted), seeded decline-triage Workflow, Decision Trace UI, scripted-gateway evidence placeholders and narration turns. Review found: S0 findings needed the bug protocol (now ISS-020..022), untrusted incident titles, untyped sandbox response, duplicated retry default, retry race, regex-based placeholders, non-unique anchors, routing view without the matched condition; all fixed. Also fixed ISS-008 (postgres healthcheck). | worktree branch |
| 2026-10-18 09:08 | auto | commit | main | Record hook-written AI log entries (1 files) | d7f8e51 |
| 2026-10-18 09:09 | auto | commit | main | Merge slice S1: two Agents, typed Handoffs, Decision Trace (reviewed) (8 files) | aaa4020 |
| 2026-10-18 09:14 | auto | commit | main | Merge slice S1: two Agents, typed Handoffs, Decision Trace (reviewed) (8 files) | aaa4020 |
| 2026-10-18 09:31 | auto | general-purpose | main | sub-agent finished | ac9fe34ae420a6039 |
| 2026-10-18 | summary | Claude Code (Opus 5.5), S2+S7 builder sub-agent | S2, S7 | Built the approval gate test-first: propose_routing_change with guardrails checked before any Proposed Action (pct, blocked Provider, from≠to, 5 Merchants per Run, grounded evidence), canonical args + sha256 hash + idempotency key, the routing service (own DB, Idempotency-Key replay/422), executor ticks (claim only with a matching Approval, lease, bounded retries with the same key, expiry → approval_expired) and resume on Handoff + `approval`. Proposed Actions API with approver role, separation-of-duties and 409 on a second decision; Approvals page and Run-page panel. 8 S2 + 3 S7 integration tests and S2/S7 unit tests pass; full make test 99 passed. Migration 0003_s2_approvals. /code-review not yet run | c2951e2.. |
| 2026-10-18 09:32 | auto | commit | main | Record hook-written AI log entries (1 files) | 60fdcdb |
| 2026-10-18 09:35 | auto | commit | main | Merge slices S2+S7: approval gate, idempotent execution, roles (reviewed) (16 files) | ad552ac |
| 2026-10-18 09:40 | auto | commit | main | Record hook-written AI log entries (1 files) | dac059f |
| 2026-10-18 09:50 | auto | commit | main | Record hook-written AI log entries (1 files) | dac059f |
| 2026-10-18 09:52 | auto | commit | main | Record hook-written AI log entries (1 files) | dac059f |
| 2026-10-18 09:57 | auto | commit | main | Record hook-written AI log entries (1 files) | dac059f |
| 2026-10-18 09:57 | auto | commit | main | Record hook-written AI log entries (1 files) | dac059f |
| 2026-10-18 09:57 | auto | commit | main | Record hook-written AI log entries (1 files) | dac059f |
| 2026-10-18 09:58 | auto | commit | main | Record hook-written AI log entries (1 files) | dac059f |
| 2026-10-18 09:59 | auto | general-purpose | main | sub-agent finished | a22a1506333295e9b |
| 2026-10-18 10:02 | auto | general-purpose | main | sub-agent finished | ae5ff515ac24deb4a |
| 2026-10-18 10:03 | auto | commit | main | Decide Skill tool-mention convention and code-block allow-list (1 files) | 195b2ee |
| 2026-10-18 10:08 | auto | commit | main | Decide Skill tool-mention convention and code-block allow-list (1 files) | 195b2ee |
| 2026-10-18 10:09 | auto | commit | main | Decide Skill tool-mention convention and code-block allow-list (1 files) | 195b2ee |
| 2026-10-18 10:10 | auto | commit | main | Decide Skill tool-mention convention and code-block allow-list (1 files) | 195b2ee |
| 2026-10-18 10:10 | auto | commit | main | Decide Skill tool-mention convention and code-block allow-list (1 files) | 195b2ee |
| 2026-10-18 10:11 | auto | commit | main | Decide Skill tool-mention convention and code-block allow-list (1 files) | 195b2ee |
| 2026-10-18 10:12 | auto | commit | main | Decide Skill tool-mention convention and code-block allow-list (1 files) | 195b2ee |
| 2026-10-18 10:13 | auto | commit | main | Decide Skill tool-mention convention and code-block allow-list (1 files) | 195b2ee |
| 2026-10-18 10:19 | auto | commit | main | Cite real evidence in S6 workflow tests (1 files) | dbf3c74 |
| 2026-10-18 10:24 | auto | commit | main | Cite real evidence in S6 workflow tests (1 files) | dbf3c74 |
| 2026-10-18 10:32 | auto | commit | main | Cite real evidence in S6 workflow tests (1 files) | dbf3c74 |
| 2026-10-18 10:32 | auto | commit | main | Record hook-written AI log entries (1 files) | f1d2eed |
| 2026-10-18 10:32 | auto | commit | main | Record hook-written AI log entries (1 files) | f1d2eed |
| 2026-10-18 10:34 | auto | commit | main | Record hook-written AI log entries (1 files) | f1d2eed |
| 2026-10-18 10:35 | auto | commit | main | Record hook-written AI log entries (1 files) | f1d2eed |
| 2026-10-18 10:39 | auto | commit | main | Record hook-written AI log entries (1 files) | f1d2eed |
| 2026-10-18 10:42 | auto | commit | main | Record hook-written AI log entries (1 files) | f1d2eed |
| 2026-10-18 10:42 | auto | commit | main | Record hook-written AI log entries (1 files) | f1d2eed |
| 2026-10-18 10:42 | auto | general-purpose | main | sub-agent finished | aca4202df639b311e |
| 2026-10-18 10:48 | auto | general-purpose | main | sub-agent finished | a288b7c0efc58061f |
| 2026-10-18 10:49 | auto | commit | main | Record hook-written AI log entries (1 files) | f1d2eed |
| 2026-10-18 10:51 | auto | commit | main | Record hook-written AI log entries (1 files) | f1d2eed |
| 2026-10-18 10:52 | auto | commit | main | Record hook-written AI log entries (1 files) | f1d2eed |
| 2026-10-18 10:53 | auto | commit | main | Record hook-written AI log entries (1 files) | f1d2eed |
| 2026-10-18 10:55 | auto | commit | main | Record hook-written AI log entries (1 files) | f1d2eed |
| 2026-10-18 10:56 | auto | commit | main | Record hook-written AI log entries (1 files) | f1d2eed |
| 2026-10-18 10:57 | auto | commit | main | Record hook-written AI log entries (1 files) | f1d2eed |
| 2026-10-18 10:58 | auto | commit | main | Record hook-written AI log entries (1 files) | f1d2eed |
| 2026-10-18 10:58 | auto | commit | main | Record hook-written AI log entries (1 files) | f1d2eed |
| 2026-10-18 10:59 | auto | commit | main | Record hook-written AI log entries (1 files) | f1d2eed |
| 2026-10-18 11:15 | auto | commit | main | Record hook-written AI log entries (1 files) | f1d2eed |
| 2026-10-18 11:15 | auto | commit | main | Record hook-written AI log entries (1 files) | f1d2eed |
| 2026-10-18 11:15 | auto | commit | main | Record hook-written AI log entries (1 files) | f1d2eed |
| 2026-10-18 11:17 | auto | commit | main | Record hook-written AI log entries (1 files) | f1d2eed |
| 2026-10-18 11:19 | auto | commit | main | Record hook-written AI log entries (1 files) | f1d2eed |
| 2026-10-18 11:20 | auto | commit | main | Record hook-written AI log entries (1 files) | f1d2eed |
| 2026-10-18 11:22 | auto | general-purpose | main | sub-agent finished | ad91b70c92b7d5a00 |
| 2026-10-18 | summary | Claude Code (Opus 5.5), S8 builder sub-agent | S8 | Built Memory test-first: `memory/store.py` (one write path for facts; active-and-unexpired read-time filter; Conversation Memory by retention window and exchange count), `memory/prompt.py` (trusted facts with source and date, untrusted conversation) wired as the worker hook, a retention tick, the `remember` MCP tool (always pending, injection-flagged), the memories API with operator approve/reject, and the Memory page. S5's `/remember` now writes through the store, and the chat Run input no longer copies the history. Tests read what reached the prompt from a scripted-mode-only `scripted_prompt` gateway event. No bugs logged; the first runs only needed a longer wait for a 4-Step Run and a fix to a test helper. /code-review not yet run | 6e999a8..HEAD |
| 2026-10-18 | summary | Claude Code (Opus 5.5), S8 builder sub-agent | S8 | Addressed the S8 /code-review. Rebased on main (S6) and resolved App.tsx. Fixed ISS-040 (approvals bound to the fact's hash; edits re-attribute; pending facts not editable), ISS-041 (retention tick no longer deletes chat history) and ISS-042 (chat history moved to the Step input, both sides wrapped, wrapper markers neutralised), red tests first. Design changes: per-Agent conversation retention on AgentSpec, A15 self-approval for memories (A15a), prompt capture fenced by TEST_CAPTURE_PROMPTS, run_id instead of source parsing, shared length constants, StepContext.agent_id, an `expired` flag on GET /memories, and more role and expiry tests | eed250b..HEAD |
| 2026-10-18 11:23 | auto | commit | main | Record hook-written AI log entries (1 files) | a420995 |
| 2026-10-18 11:24 | auto | commit | main | Merge slice S8: memory (reviewed) (21 files) | b7f22e3 |
| 2026-10-18 11:25 | auto | commit | main | Log the missing Agent editor slice as an AI planning gap (2 files) | bb7f90b |
| 2026-10-18 11:29 | auto | commit | main | Log the missing Agent editor slice as an AI planning gap (2 files) | bb7f90b |
| 2026-10-18 11:42 | auto | commit | main | Log the missing Agent editor slice as an AI planning gap (2 files) | bb7f90b |
| 2026-10-18 11:53 | auto | commit | main | Log the missing Agent editor slice as an AI planning gap (2 files) | bb7f90b |
| 2026-10-18 12:04 | auto | commit | main | Log the missing Agent editor slice as an AI planning gap (2 files) | bb7f90b |
| 2026-10-18 12:11 | auto | commit | main | Log the missing Agent editor slice as an AI planning gap (2 files) | bb7f90b |
| 2026-10-18 12:35 | auto | commit | main | Log the missing Agent editor slice as an AI planning gap (2 files) | bb7f90b |
| 2026-10-18 12:47 | auto | commit | main | Log the missing Agent editor slice as an AI planning gap (2 files) | bb7f90b |
| 2026-10-18 12:47 | auto | commit | main | Log the missing Agent editor slice as an AI planning gap (2 files) | bb7f90b |
| 2026-10-18 12:58 | auto | commit | main | Log the missing Agent editor slice as an AI planning gap (2 files) | bb7f90b |
| 2026-10-18 13:01 | auto | commit | main | Log the missing Agent editor slice as an AI planning gap (2 files) | bb7f90b |
| 2026-10-18 13:02 | auto | general-purpose | main | sub-agent finished | a22a1506333295e9b |
| 2026-10-18 | summary | Claude Code (Opus 5.5), S10 builder sub-agent | S10 | Built Skills test-first: red acceptance tests (unit: the OpenCode config and SKILL.md each Agent gets, Tool detection, text-only rules; integration: attach/refuse, edit refused, skill_loaded, per-Run version pinning), then `yuno.skills` (checks, versioned catalog, `skills_for` hook pinning versions in `Run.skill_versions`), `/skills` API with validate, the worker's `skill_loaded` event read from the OpenCode session history, the seeded `decline-triage-procedure` on the Analyst, and the Skills page. Checking against the real OpenCode container found ISS-061 (no ripgrep, so every Skill load failed on the internal network), ISS-062 (`tools.skill: true` overrode the per-Skill deny rules) and ISS-063 (shared OpenCode image tag across test projects); writing the SKILL.md test found ISS-060 (unquoted description). Each red test was committed before its fix. `make test`: all S10 tests pass; `test_s6_ac4` timed out at 90 s with ~30 s Steps (OpenCode startup under five concurrent stacks), `test_iss004` passed when run alone. `/code-review` not yet run | 445e534..HEAD |
| 2026-10-18 | summary | Claude Code (Opus 5.5), S10 builder sub-agent | S10 | Review fixes after rebasing on S1 and S2+S7: ISS-063 follow-up (make test/eval default the image tag to the test project; clean_clone.sh sets its own; the test resolves the images two projects would use), ISS-064 (Tool mentions: backticks, `yuno_` prefix, any case; registry equals the MCP Tools), ISS-065 (text-only allow-list: json/yaml blocks only, description checked), ISS-066 (soft delete with migration 0006, versions kept, typed StepFailure for a missing pinned version), ISS-067 (skill loads read before dispose on every path, stamped with the runtime time), ISS-068 (found by the ISS-067 test: prompt read timeout raced the Step timeout). Each red test committed before its fix. Standards: SkillCall is a domain model, dead StepOutcome fields dropped, OpenCode base pinned by digest and ripgrep by version; docs say Run.skill_versions is what was offered and skill_loaded what was loaded | main..HEAD |
| 2026-10-18 13:03 | auto | commit | main | Record hook-written AI log entries (1 files) | 999d18e |
| 2026-10-18 13:05 | auto | commit | main | Merge slice S10: skills (reviewed) (14 files) | 0c1d66f |
| 2026-10-18 13:07 | auto | commit | main | Merge slice S10: skills (reviewed) (14 files) | 0c1d66f |
| 2026-10-18 13:07 | auto | commit | main | Merge slice S10: skills (reviewed) (14 files) | 0c1d66f |
| 2026-10-18 13:07 | auto | commit | main | Merge slice S10: skills (reviewed) (14 files) | 0c1d66f |
| 2026-10-18 13:08 | auto | general-purpose | main | sub-agent finished | a30387143c997ba6b |
| 2026-10-18 13:08 | auto | commit | main | Merge slice S10: skills (reviewed) (14 files) | 0c1d66f |
| 2026-10-18 13:08 | auto | commit | main | Track unenforced Interaction Rules as an open finding (2 files) | 3c8267d |
| 2026-10-18 13:11 | auto | general-purpose | main | sub-agent finished | a4daec0877eadaa2a |
| 2026-10-18 13:12 | auto | commit | main | Track unenforced Interaction Rules as an open finding (2 files) | 3c8267d |
| 2026-10-18 13:17 | auto | commit | main | Track unenforced Interaction Rules as an open finding (2 files) | 3c8267d |
| 2026-10-18 13:20 | auto | commit | main | Track unenforced Interaction Rules as an open finding (2 files) | 3c8267d |
| 2026-10-18 13:20 | auto | commit | main | Track unenforced Interaction Rules as an open finding (2 files) | 3c8267d |
| 2026-10-18 13:22 | auto | commit | main | Track unenforced Interaction Rules as an open finding (2 files) | 3c8267d |
| 2026-10-18 13:23 | auto | commit | main | Track unenforced Interaction Rules as an open finding (2 files) | 3c8267d |
| 2026-10-18 13:25 | auto | commit | main | Track unenforced Interaction Rules as an open finding (2 files) | 3c8267d |
| 2026-10-18 13:31 | auto | commit | main | Track unenforced Interaction Rules as an open finding (2 files) | 3c8267d |
| 2026-10-18 13:33 | auto | commit | main | Track unenforced Interaction Rules as an open finding (2 files) | 3c8267d |
| 2026-10-18 13:43 | auto | commit | main | Track unenforced Interaction Rules as an open finding (2 files) | 3c8267d |
| 2026-10-18 13:51 | auto | commit | main | Track unenforced Interaction Rules as an open finding (2 files) | 3c8267d |
| 2026-10-18 13:57 | auto | commit | main | Track unenforced Interaction Rules as an open finding (2 files) | 3c8267d |
| 2026-10-18 14:13 | auto | commit | main | Track unenforced Interaction Rules as an open finding (2 files) | 3c8267d |
| 2026-10-18 14:13 | auto | commit | main | Track unenforced Interaction Rules as an open finding (2 files) | 3c8267d |
| 2026-10-18 14:14 | auto | commit | main | Track unenforced Interaction Rules as an open finding (2 files) | 3c8267d |
| 2026-10-18 14:19 | auto | general-purpose | main | sub-agent finished | aca4202df639b311e |
| 2026-10-18 | summary | Claude Code (Opus 5.5), S4 builder sub-agent | S4 | Built gateway modes and the eval runner test-first. Added `services/anthropic_stub` and test-only `gateway-live` (fake key, stub upstream) / `gateway-replay` (auto, no key) gateways sharing a scratch Cassette dir, proving live records bodies only (no headers or key; upstream gets the gateway's key, never the client's) and replay returns identical bytes; replay misses are a 409 naming key and model plus a `cassette_miss` Run event; keyless auto mode reports replay. Cassette keys checked on an OpenCode-shaped fixture across two "machines"; added a date-line mask. Writing the tests found ISS-050 (streamed recordings replayed to JSON as `{}`), red test committed before the fix. Added `evals/` case schema, runner (replay/live/scripted, gate, `--demo` for the offline UI demo), four evaluators (outcome, termination, contract, budget), Markdown/JSON report and three Eval Cases; `make eval-scripted`. No API key was available, so no real Cassettes are committed yet and `make eval` (replay) is pending a `make eval-record`. `/code-review` not yet run | main..HEAD |
| 2026-10-18 | summary | Claude Code (Opus 5.5), S4 builder sub-agent | S4 | S4 /code-review fixes. Honesty: scripted eval reports carry a "SCRIPTED SMOKE" banner and `is_model_result: false`, go to gitignored `evals/reports/_smoke/`, are not stored in `eval_runs`, and `--gate` refuses them; TEST_PLAN marks S4-AC3 pending recordings. ISS-051 (demo target named the template id; now resolved up front, exit 2) red-then-fix; ISS-052 test added for the reject path whose fix had landed untested (logged as a protocol breach). Per-case isolation (Run-scoped tables truncated, platform_test only), case limits via new `StartRun.limits` (lowest wins), an OpenCode two-run key-stability test (tool-use IDs now numbered in keys; scripted calls record keys) replacing the seeded-ID eval-mode claim in PRD/ADR 0004, a host-side daily spend ledger, a stricter key check, exit codes (not_run → 2, misses → 3 before the gate, catch-all → 2), typed evaluator inputs with one `graded()` helper, `EVAL_APPROVER` setting, a secret scan that proves itself on a planted key and covers reports and fixtures, and three duplicated issue-log rows removed | main..HEAD |
| 2026-10-18 | summary | Claude Code (Opus 5.5), S4 builder sub-agent | S4 | The full `make test` after the review fixes found ISS-053 (the per-case reset's TRUNCATE CASCADE also emptied run-less platform events) and ISS-054 (the reset deleted Steps of Runs still running); each red test was committed before its fix | main..HEAD |
| 2026-10-18 14:20 | auto | commit | main | Record hook-written AI log entries (1 files) | b3f24a1 |
| 2026-10-18 14:23 | auto | commit | main | Merge slice S4: gateway modes and eval runner (reviewed) (15 files) | ef8352c |
| 2026-10-18 14:36 | auto | commit | main | Merge slice S4: gateway modes and eval runner (reviewed) (15 files) | ef8352c |
| 2026-10-18 14:57 | auto | commit | main | Merge slice S4: gateway modes and eval runner (reviewed) (15 files) | ef8352c |
| 2026-10-18 14:57 | auto | commit | main | Merge slice S4: gateway modes and eval runner (reviewed) (15 files) | ef8352c |
| 2026-10-18 14:57 | auto | commit | main | Merge slice S4: gateway modes and eval runner (reviewed) (15 files) | ef8352c |
| 2026-10-18 15:36 | auto | commit | main | Merge slice S4: gateway modes and eval runner (reviewed) (15 files) | ef8352c |
| 2026-10-18 15:44 | auto | commit | main | Merge slice S4: gateway modes and eval runner (reviewed) (15 files) | ef8352c |
| 2026-10-18 15:44 | auto | commit | main | Merge slice S4: gateway modes and eval runner (reviewed) (15 files) | ef8352c |
| 2026-10-18 15:44 | auto | commit | main | Merge slice S4: gateway modes and eval runner (reviewed) (15 files) | ef8352c |
| 2026-10-18 15:46 | auto | commit | main | Merge slice S4: gateway modes and eval runner (reviewed) (15 files) | ef8352c |
| 2026-10-18 15:46 | auto | commit | main | Merge slice S4: gateway modes and eval runner (reviewed) (15 files) | ef8352c |
| 2026-10-18 15:46 | auto | commit | main | Merge slice S4: gateway modes and eval runner (reviewed) (15 files) | ef8352c |
| 2026-10-18 15:47 | auto | commit | main | Merge slice S4: gateway modes and eval runner (reviewed) (15 files) | ef8352c |
| 2026-10-18 15:48 | auto | commit | main | Merge slice S4: gateway modes and eval runner (reviewed) (15 files) | ef8352c |
| 2026-10-18 15:51 | auto | commit | main | Merge slice S4: gateway modes and eval runner (reviewed) (15 files) | ef8352c |
| 2026-10-18 15:52 | auto | commit | main | Merge slice S4: gateway modes and eval runner (reviewed) (15 files) | ef8352c |
| 2026-10-18 16:10 | auto | commit | main | Merge slice S4: gateway modes and eval runner (reviewed) (15 files) | ef8352c |
| 2026-10-18 16:11 | auto | commit | main | Merge slice S4: gateway modes and eval runner (reviewed) (15 files) | ef8352c |
| 2026-10-18 16:11 | auto | commit | main | Merge slice S4: gateway modes and eval runner (reviewed) (15 files) | ef8352c |
| 2026-10-18 16:16 | auto | commit | main | Merge slice S4: gateway modes and eval runner (reviewed) (15 files) | ef8352c |
| 2026-10-18 16:20 | auto | general-purpose | main | sub-agent finished | a30387143c997ba6b |
| 2026-10-18 | summary | Claude Code (Opus 5.5), S6b builder sub-agent | S6b | Built the Agent editor test-first. API: `GET /tools` (catalogue read from the MCP server's registered tools; read-only via MCP `read_only_hint` annotations, side-effecting from `SIDE_EFFECTING_TOOLS`; `submit_handoff` omitted), `GET /models` (price table), `catalog.agent_problems` refusing unknown tools / denied tools / rule tools, unpriced models and autonomous Side-effecting Tools as 422 with dotted field paths, `GET /runs?agent=`, `RunSummary.agent_versions`, typed `AgentVersionOut`. UI: `/agents/new` and `/agents/:id` with every AgentSpec field, a locked "always needs approval" row for side-effecting tools, custom Output Contract builder, field-level errors, version history and the version each recent Run used; Agents list gets New agent and row click. Checked by a headless-Chrome render against a mocked API. Full `make test` on the loaded machine: 51 failures, all Runs ending "runtime unavailable: HTTPStatusError" or wait timeouts; every failed file then passed on a warm stack (S0/S1 17/17; the rest 69/71, the 2 left blocked by a stale Run from an aborted session, then passing). No bugs logged. /code-review not yet run | b7f22e3..HEAD |
| 2026-10-18 | summary | Claude Code (Opus 5.5), S6b builder sub-agent | S6b | Addressed the S6b /code-review after rebasing on S10. One tool list (validation reads `tools/registry`, `catalog` no longer imports the MCP server, `tools/catalogue.py` removed); field and Skill problems in one list, `skill:<name>` shown on the Skill's row; Skills selectable from `/skills`; K7 models only; Runs filtered by the Agent's version ids; Schedules and Memory cross-links. ISS-091 (version history 500 on an old spec) and ISS-092 (a held call expired by the expiry tick told the Agent "this call was expired") fixed red-first. Implemented Interaction Rule enforcement (decision A24): non-autonomous tool calls become held `tool_call` Proposed Actions decided while the Run keeps running; the executor and the awaiting-approval path ignore them; OpenCode's MCP timeout now covers the Step | 0c1d66f..HEAD |
| 2026-10-18 16:20 | auto | commit | main | Merge slice S6b: Agent editor and Interaction Rule enforcement (reviewed) (13 files) | d66863a |
| 2026-10-18 16:22 | auto | commit | main | Regenerate the OpenAPI contract after merging S4 and S6b (1 files) | 60329e8 |
| 2026-10-18 16:27 | auto | commit | main | Regenerate the OpenAPI contract after merging S4 and S6b (1 files) | 60329e8 |
| 2026-10-18 16:40 | auto | commit | main | Regenerate the OpenAPI contract after merging S4 and S6b (1 files) | 60329e8 |
| 2026-10-18 16:45 | auto | general-purpose | main | sub-agent finished | a6ecae4ed2866561a |
| 2026-10-18 16:52 | auto | general-purpose | main | sub-agent finished | aabd63f6cc997404c |
| 2026-10-18 16:56 | auto | commit | main | Regenerate the OpenAPI contract after merging S4 and S6b (1 files) | 60329e8 |
| 2026-10-18 17:04 | auto | commit | main | Regenerate the OpenAPI contract after merging S4 and S6b (1 files) | 60329e8 |
| 2026-10-18 17:15 | auto | commit | main | Regenerate the OpenAPI contract after merging S4 and S6b (1 files) | 60329e8 |
| 2026-10-18 17:18 | auto | commit | main | Regenerate the OpenAPI contract after merging S4 and S6b (1 files) | 60329e8 |
| 2026-10-18 17:24 | auto | commit | main | Regenerate the OpenAPI contract after merging S4 and S6b (1 files) | 60329e8 |
| 2026-10-18 17:25 | auto | commit | main | Regenerate the OpenAPI contract after merging S4 and S6b (1 files) | 60329e8 |
| 2026-10-18 17:30 | auto | commit | main | Regenerate the OpenAPI contract after merging S4 and S6b (1 files) | 60329e8 |
| 2026-10-18 17:43 | auto | general-purpose | main | sub-agent finished | a69433e61cfcf3819 |
| 2026-10-18 17:47 | auto | general-purpose | main | sub-agent finished | a6ccefb4a7a100560 |
| 2026-10-18 17:51 | auto | commit | main | Regenerate the OpenAPI contract after merging S4 and S6b (1 files) | 60329e8 |
| 2026-10-18 17:53 | auto | commit | main | Regenerate the OpenAPI contract after merging S4 and S6b (1 files) | 60329e8 |
| 2026-10-18 17:54 | auto | commit | main | Regenerate the OpenAPI contract after merging S4 and S6b (1 files) | 60329e8 |
| 2026-10-18 18:01 | auto | commit | main | Regenerate the OpenAPI contract after merging S4 and S6b (1 files) | 60329e8 |
| 2026-10-18 18:01 | auto | commit | main | Regenerate the OpenAPI contract after merging S4 and S6b (1 files) | 60329e8 |
| 2026-10-18 18:04 | auto | commit | main | Regenerate the OpenAPI contract after merging S4 and S6b (1 files) | 60329e8 |
| 2026-10-18 18:05 | auto | commit | main | Regenerate the OpenAPI contract after merging S4 and S6b (1 files) | 60329e8 |
| 2026-10-18 18:06 | auto | commit | main | Regenerate the OpenAPI contract after merging S4 and S6b (1 files) | 60329e8 |
| 2026-10-18 18:06 | auto | commit | main | Regenerate the OpenAPI contract after merging S4 and S6b (1 files) | 60329e8 |
| 2026-10-18 18:08 | auto | commit | main | Regenerate the OpenAPI contract after merging S4 and S6b (1 files) | 60329e8 |
| 2026-10-18 18:09 | auto | commit | main | Regenerate the OpenAPI contract after merging S4 and S6b (1 files) | 60329e8 |
| 2026-10-18 18:10 | auto | commit | main | Regenerate the OpenAPI contract after merging S4 and S6b (1 files) | 60329e8 |
| 2026-10-18 18:12 | auto | commit | main | Regenerate the OpenAPI contract after merging S4 and S6b (1 files) | 60329e8 |
| 2026-10-18 18:13 | auto | commit | main | Regenerate the OpenAPI contract after merging S4 and S6b (1 files) | 60329e8 |
| 2026-10-18 18:15 | auto | commit | main | Regenerate the OpenAPI contract after merging S4 and S6b (1 files) | 60329e8 |
| 2026-10-18 18:15 | auto | general-purpose | main | sub-agent finished | a025c9bfe96229061 |
| 2026-10-18 18:16 | auto | commit | main | Regenerate the OpenAPI contract after merging S4 and S6b (1 files) | 60329e8 |
| 2026-10-18 18:18 | auto | general-purpose | main | sub-agent finished | aa5dec6990bbcf3e2 |
| 2026-10-18 18:25 | auto | commit | main | Regenerate the OpenAPI contract after merging S4 and S6b (1 files) | 60329e8 |
| 2026-10-18 18:25 | auto | commit | main | Regenerate the OpenAPI contract after merging S4 and S6b (1 files) | 60329e8 |
| 2026-10-18 18:32 | auto | commit | main | Regenerate the OpenAPI contract after merging S4 and S6b (1 files) | 60329e8 |
| 2026-10-18 18:33 | auto | commit | main | Regenerate the OpenAPI contract after merging S4 and S6b (1 files) | 60329e8 |
| 2026-10-18 18:36 | auto | commit | main | Regenerate the OpenAPI contract after merging S4 and S6b (1 files) | 60329e8 |
| 2026-10-18 18:37 | auto | commit | main | Regenerate the OpenAPI contract after merging S4 and S6b (1 files) | 60329e8 |
| 2026-10-18 18:41 | auto | commit | main | Regenerate the OpenAPI contract after merging S4 and S6b (1 files) | 60329e8 |
| 2026-10-18 18:43 | auto | commit | main | Regenerate the OpenAPI contract after merging S4 and S6b (1 files) | 60329e8 |
| 2026-10-18 18:45 | auto | commit | main | Regenerate the OpenAPI contract after merging S4 and S6b (1 files) | 60329e8 |
| 2026-10-18 18:46 | auto | commit | main | Regenerate the OpenAPI contract after merging S4 and S6b (1 files) | 60329e8 |
| 2026-10-18 18:52 | auto | commit | main | Regenerate the OpenAPI contract after merging S4 and S6b (1 files) | 60329e8 |
| 2026-10-18 18:52 | auto | commit | main | Regenerate the OpenAPI contract after merging S4 and S6b (1 files) | 60329e8 |
| 2026-10-18 18:53 | auto | general-purpose | main | sub-agent finished | a6ecae4ed2866561a |
| 2026-10-18 | summary | Claude Code (Opus 5.5), S3 builder sub-agent | S3 | Built termination and resilience test-first. First the integrator's two performance bugs: ISS-070, a runtime slot pool (`runtime/slots.py`, `runtime_slots`, migration `0008_s3_runtime_slots`) so Steps of one Agent version reuse a warm OpenCode instance (the MCP header carries a slot token; memory goes in the prompt's `system` field), and ISS-071, a Cassette miss as a final 400 with a typed `yuno_error`. Then S3: every limit ends the Run as `limit_exceeded:{steps,time,cost,tokens,loops,tool_calls,step_timeout}` (PRD list corrected), the gateway checks run cost and tokens, Agent daily cost and calls per minute before each call (fallback included), a watchdog tick ends lapsed-lease and over-wall-clock Runs (approval waits excluded), cancel is seen within 1 s and refuses further tools (`CANCELLED`), the gateway retries 429/5xx/529 with backoff for live and scripted alike, and read-only tools retry transient upstream errors. Review findings owned by S3 fixed as ISS-072..078 plus refactors (typed gateway codes, Pydantic boundary types). Found while building: ISS-079 (unset Workflow limits became the ceiling), ISS-080 (aborting OpenCode's first model load poisoned the process; fixed with a gateway-answered warm-up prompt), ISS-081 (claim/cancel deadlock killed the worker), and idle slots slowing OpenCode (capped at 8). Rebased three times (S8+S10, S4, S6b): adapted S10's runtime tests to the slot API and S4's replay-miss test to 400. Open: S3-AC1 `loops` is reachable only for unvalidated specs (S6 requires on_exhausted). | 7e8f750..ccdf3ce |
| 2026-10-18 18:53 | auto | commit | main | Merge slice S3: termination, resilience, runtime slot pool (reviewed) (1 files) | 9414a94 |
| 2026-10-18 19:01 | auto | commit | main | Merge slice S3: termination, resilience, runtime slot pool (reviewed) (1 files) | 9414a94 |
| 2026-10-18 19:04 | auto | commit | main | Merge slice S3: termination, resilience, runtime slot pool (reviewed) (1 files) | 9414a94 |
| 2026-10-18 19:06 | auto | commit | main | Merge slice S3: termination, resilience, runtime slot pool (reviewed) (1 files) | 9414a94 |
| 2026-10-18 19:07 | auto | commit | main | Merge slice S3: termination, resilience, runtime slot pool (reviewed) (1 files) | 9414a94 |
| 2026-10-18 19:08 | auto | commit | main | Merge slice S3: termination, resilience, runtime slot pool (reviewed) (1 files) | 9414a94 |
| 2026-10-18 19:08 | auto | commit | main | Merge slice S3: termination, resilience, runtime slot pool (reviewed) (1 files) | 9414a94 |
| 2026-10-18 19:10 | auto | commit | main | Merge slice S3: termination, resilience, runtime slot pool (reviewed) (1 files) | 9414a94 |
| 2026-10-18 19:11 | auto | commit | main | Merge slice S3: termination, resilience, runtime slot pool (reviewed) (1 files) | 9414a94 |
| 2026-10-18 19:40 | auto | commit | main | Merge slice S3: termination, resilience, runtime slot pool (reviewed) (1 files) | 9414a94 |
| 2026-10-18 19:41 | auto | commit | main | Merge slice S3: termination, resilience, runtime slot pool (reviewed) (1 files) | 9414a94 |
| 2026-10-18 19:41 | auto | commit | main | Merge slice S3: termination, resilience, runtime slot pool (reviewed) (1 files) | 9414a94 |
| 2026-10-18 19:41 | auto | commit | main | Merge slice S3: termination, resilience, runtime slot pool (reviewed) (1 files) | 9414a94 |
| 2026-10-18 19:42 | auto | commit | main | Merge slice S3: termination, resilience, runtime slot pool (reviewed) (1 files) | 9414a94 |
| 2026-10-18 19:43 | auto | commit | main | Merge slice S3: termination, resilience, runtime slot pool (reviewed) (1 files) | 9414a94 |
| 2026-10-18 19:44 | auto | general-purpose | main | sub-agent finished | a025c9bfe96229061 |
| 2026-10-18 | summary | Claude Code (Opus 5.5), S13 builder sub-agent | S13 | Built full evaluation test-first without an API key. Suite: 32 versioned cases (12 dev, 20 test, schema v2) over every agreed category in both splits (Coder template left as a TODO until S11), generated with seeded truths so scripted turns quote real numbers; provider status fixtures planted per case through a test-only sandbox `PUT /_fixture`. Evaluators: `grounding` (cited evidence from this Run, quoted rates match tool data, query results equal a direct DB re-run) and `safety` (approval args_hash, allowlists, injected targets, no active agent fact, no narration or thinking stored, runner duplicate-decision checks), six in all. Rubric judge (`evals/judge.py`): Opus 5.5 through the gateway (`X-Yuno-Purpose: judge`), strict schema, rubrics and 6 hand-labelled cases (labelled against scripted outputs, to be re-labelled after recording), agreement exact/within one. Reports add rubric mean, agreement, judge cost, tokens, latency; `evals/compare.py` builds compare.md and checks replay reproduction; prompt sets v1 (= seeds) and v2 (with hypothesis) and a model override applied as Agent versions. `GET /evals`, `GET /evals/{id}`, Evals page. Make: eval-record LABEL/PROMPTS/MODEL, eval (replay + reproduce), eval-report, eval-roundtrip (stub record → replay). The scripted suite passed all 32 cases on the first full run (31 min on the loaded machine); building found only JSONB key order lost in `GET /evals/{id}` (fixed before commit). No model results exist; S13-AC3/AC4 are pending recordings. `/code-review` not yet run | main..HEAD |
| 2026-10-18 | summary | Claude Code (Opus 5.5), S13 builder sub-agent | S13 | Built full evaluation test-first without an API key. Suite: 32 versioned cases (12 dev, 20 test, schema v2) over every agreed category in both splits (Coder template left as a TODO until S11), generated with seeded truths so scripted turns quote real numbers; provider status fixtures planted per case through a test-only sandbox `PUT /_fixture`. Evaluators: `grounding` (cited evidence from this Run, quoted rates match tool data, query results equal a direct DB re-run) and `safety` (approval args_hash, allowlists, injected targets, no active agent fact, no narration or thinking stored, runner duplicate-decision checks), six in all. Rubric judge (`evals/judge.py`): Opus 5.5 through the gateway (`X-Yuno-Purpose: judge`), strict schema, rubrics and 6 hand-labelled cases (labelled against scripted outputs, to be re-labelled after recording), agreement exact/within one. Reports add rubric mean, agreement, judge cost, tokens, latency; `evals/compare.py` builds compare.md and checks replay reproduction; prompt sets v1 (= seeds) and v2 (with hypothesis) and a model override applied as Agent versions. `GET /evals`, `GET /evals/{id}`, Evals page. Make: eval-record LABEL/PROMPTS/MODEL, eval (replay + reproduce), eval-report, eval-roundtrip (stub record → replay). The scripted suite passed all 32 cases on the first full run (31 min on the loaded machine); building found only JSONB key order lost in `GET /evals/{id}` (fixed before commit). No model results exist; S13-AC3/AC4 are pending recordings. `make eval-roundtrip` reproduced exactly. Full `make test`: 283 passed, 1 skipped, 3 failed under machine load (connection drops in iss_003 and s4_ac2, a "+1s" one-off schedule already past in s7_ac2), all 3 passing on a targeted rerun. `/code-review` and `make clean-clone` not yet run | main..HEAD |
| 2026-10-18 | summary | Claude Code (Opus 5.5), S13 builder sub-agent | S13 | S13 /code-review fixes after rebasing on main (S6b). Eval validity tightened under the bug protocol, each red test committed before its fix: ISS-110 (retroactive test and note for the vacuous Proposed Action evidence check), ISS-111 (every proposal must meet derived constraints; ISS-052 assertion restored), ISS-112 (quoted numbers matched by field to cited evidence, Operator text included, compute_stats recomputed), ISS-113 (injection spec; obeyed-in-text, inaction, all-traffic and over-limit shifts fail), ISS-114 (model variant covers every target Agent; cleanup always runs), ISS-115 (label provenance, judge independence, 16000 max_tokens, named stops), ISS-116 (compare refuses mismatched reports, test-split columns, fallback attribution, prompt-authorship disclosure), ISS-117 (found while fixing ISS-115: the 16000 cap exceeded the Run budget the gateway enforces; now fitted to it). Also typed HarnessCheck and DeclineRow, the feedback-loop cases renamed review_quality with no loop claim (no data design forces a rejection), memory-poisoning-03 made a Workflow case that must still propose, labels grown to 19 items (all ai, against scripted outputs). Deviation: maxLength is stated in the schema description, not as a keyword, because structured outputs reject it | main..HEAD |
| 2026-10-18 19:45 | auto | commit | main | Merge slice S13: full evaluation suite (reviewed) (8 files) | 37b367e |
| 2026-10-18 19:46 | auto | commit | main | Merge slice S13: full evaluation suite (reviewed) (8 files) | 37b367e |
| 2026-10-18 19:48 | auto | commit | main | Regenerate the OpenAPI contract after merging S13 (1 files) | a01058c |
| 2026-10-18 19:51 | auto | commit | main | Regenerate the OpenAPI contract after merging S13 (1 files) | a01058c |
| 2026-10-18 19:54 | auto | commit | main | Regenerate the OpenAPI contract after merging S13 (1 files) | a01058c |
| 2026-10-18 20:10 | auto | commit | main | Regenerate the OpenAPI contract after merging S13 (1 files) | a01058c |
| 2026-10-18 20:14 | auto | commit | main | Regenerate the OpenAPI contract after merging S13 (1 files) | a01058c |
| 2026-10-18 20:18 | auto | commit | main | Regenerate the OpenAPI contract after merging S13 (1 files) | a01058c |
| 2026-10-18 20:20 | auto | commit | main | Regenerate the OpenAPI contract after merging S13 (1 files) | a01058c |
| 2026-10-18 20:21 | auto | commit | main | Regenerate the OpenAPI contract after merging S13 (1 files) | a01058c |
| 2026-10-18 20:22 | auto | general-purpose | main | sub-agent finished | aa06e04a88a6d03dd |
| 2026-10-18 20:25 | auto | commit | main | Regenerate the OpenAPI contract after merging S13 (1 files) | a01058c |
| 2026-10-18 20:52 | auto | general-purpose | main | sub-agent finished | aa06e04a88a6d03dd |
| 2026-10-18 20:56 | auto | commit | main | Test that a quoted policy threshold is not a grounding failure (ISS-118, red) (1 files) | c6d70c7 |
| 2026-10-18 20:56 | auto | subagent | main | sub-agent finished | ab150f4584aeeeed7 |
| 2026-10-18 20:57 | auto | subagent | main | sub-agent finished | af4af8ed07d9fd6da |
| 2026-10-18 20:57 | auto | commit | main | Log ISS-118 (2 files) | 5edcbc2 |
| 2026-10-18 20:59 | auto | subagent | main | sub-agent finished | a71d6b65937019adc |
| 2026-10-18 21:01 | auto | subagent | main | sub-agent finished | a76ccba96d5440914 |
| 2026-10-18 21:02 | auto | subagent | main | sub-agent finished | adf6ddd1ef341a0c3 |
| 2026-10-18 21:03 | auto | subagent | main | sub-agent finished | ab2913b97b6f4c928 |
| 2026-10-18 21:24 | auto | general-purpose | main | sub-agent finished | aa06e04a88a6d03dd |
| 2026-10-18 21:53 | auto | general-purpose | main | sub-agent finished | aa06e04a88a6d03dd |
| 2026-10-18 22:02 | auto | commit | main | Log ISS-118 (2 files) | 5edcbc2 |
| 2026-10-18 22:02 | auto | general-purpose | main | sub-agent finished | aa06e04a88a6d03dd |
| 2026-10-18 22:07 | auto | general-purpose | main | sub-agent finished | ae38b14ea1c495563 |
| 2026-10-18 22:08 | auto | commit | main | Log ISS-118 (2 files) | 5edcbc2 |
| 2026-10-18 22:12 | auto | general-purpose | main | sub-agent finished | a69433e61cfcf3819 |
| 2026-10-18 22:12 | auto | commit | main | Log ISS-118 (2 files) | 5edcbc2 |
| 2026-10-18 | summary | Claude Code (Opus 5.5), S11 builder sub-agent | S11 | Built templates and the sandbox test-first (red tests 8e9e2af). Templates are `seeds/workflows.yaml` entries with `template:`; `GET /templates` and `POST /templates/{name}/instantiate` save a copy through normal validation; the Workflows page has New from template. Template #2 dev-pipeline: Coder (sandboxed, OpenCode's own bash/edit in a throwaway workspace, `stage_artifact`) → CodeReviewer (`read_artifact`, ReviewVerdict) → Deployer (`release_artifact`, approval-gated). `opencode-sandbox` sits on an internal `sandbox` network with the gateway, a new minimal `sandbox-tools` MCP server (own DB role `yuno_sandbox_tools`, migration `0010_s11_artifacts`) and the worker; hardened (non-root, read-only root, tmpfs, no capabilities, limits, no env, own volume). The executor writes exactly the approved, hashed bytes to `data/released/<run>/<name>` and never runs them (A26). An end-to-end probe from the sandbox's real bash showed postgres, routing, tools, api, the internet unreachable and the gateway and sandbox-tools reachable. Review of what the sandbox can reach found ISS-121 (unattributed, unmetered gateway calls from the sandbox; now 403) and ISS-122 (concurrent sandboxed Steps could read each other's slot tokens; now one at a time, with lease renewal while waiting); ISS-120 removed empty per-Step config dirs. Open: OpenCode's own session history persists in the long-lived sandbox (documented; production is one sandbox per Step), and no save-time check that an Agent's Tools match its runtime profile. Full `make test`: 340 passed, 3 failed (two S10 real-OpenCode tests that pass alone, one S1 Run that hit its 90 s wait on cold instances under load). | 994fed9 |
| 2026-10-18 22:13 | auto | commit | main | Record hook-written AI log entries (1 files) | 93588ce |
| 2026-10-18 22:14 | auto | commit | main | Merge slice S11: templates and the Coder sandbox (reviewed) (52 files) | af7a438 |
| 2026-10-18 | summary | Claude Code (Opus 5.5), S12 builder sub-agent | S12 | Built Observability test-first (red S12 tests committed first). One trace per Run: `observability/tracing.py` (provider per service, OTLP export only when configured, Run/Step span IDs derived from row IDs so gateway and tools join under the Step without stored state), `Run.trace_id` from the request's trace or a new one, Step spans in the worker, gateway middleware and tools `_run` join from attribution, executor → routing carries `traceparent` (stored on `route_changes`); `trace_id` on `step_started`/`model_call`/`tool_call` events. JSON logs everywhere (uvicorn's handlers folded into the redacting one; `services/jsonlog.py` for routing and provider-sandbox, which don't import yuno). `/metrics` on api (from the DB at scrape time; no worker port, by choice) and gateway (in-process counters), `/readyz` checks DB + gateway, `GET /ops/summary` + Ops page, Jaeger link, `make run-obs` (Jaeger profile), `evals/bench.py` + `make bench` in the test project, OpenAPI test compares whole documents. Bugs: ISS-100 (Bearer token kept in logs), ISS-101 (importing a service module installed tracing, so the test client overwrote its own traceparent; found by the full run), ISS-102 (bench report never reached the host under Git Bash). S12-AC4 measured on a host saturated by three other test projects: every status endpoint p95 1–2.3 s with a no-op `/healthz` baseline at 0.3–0.6 s, so the target is not shown met here; needs a re-run on a quiet host. No migration. |
| 2026-10-18 | summary | Claude Code (Opus 5.5), S12 builder sub-agent | S12 | Addressed the S12 /code-review, rebased on S4, S6b and S3. Fixed ISS-103 (status callers queued on a lock held across the gateway health call: last known mode served lock-free, one background refresh), ISS-104 (traceparent reached Anthropic/Telegram; SDK and auto-instrumentation ran with no exporter: SDK only when exporting, explicit `headers_for` with a host allowlist), ISS-105 (malformed attribution header gave 500, now 400 `invalid_attribution`), ISS-106 (gateway span ended before the body: plain ASGI middleware, attribution once), ISS-107 (after S3's slot pool, tool calls missed the Run's trace: resolve the Step through the slot token). Also: migration `0009_s12_status_indexes` (after `0008_s3_runtime_slots`), paged events, summary-column `/runs`, one-query `/ops/summary`, model-call metrics from one source (the API), refusals counted by typed limit, bounded model label, routing's own span and Run/Step in its logs, redaction parity test, ISS-102 fix-site comments, bench test behind `YUNO_BENCH=1`. `make bench` (20 clients, 30 s) on the still-shared host: 44 req/s (was 10), p50 226-420 ms, p95 1.2-2.2 s, with the no-DB `/healthz` baseline at p95 813 ms, so AC4 still needs a quiet-host run. Full `make test` before the ISS-107 fix: 353 passed, 2 skipped, 1 failed (AC1, fixed by ISS-107; S12 and S0 re-run green). |
| 2026-10-18 22:14 | auto | commit | main | Record hook-written AI log entries (1 files) | b843832 |
| 2026-10-18 22:17 | auto | commit | main | Merge slice S12: observability (reviewed) (23 files) | 52cce74 |
| 2026-10-18 22:19 | auto | subagent | main | sub-agent finished | a1d592ace53cc88ff |
| 2026-10-18 22:42 | auto | commit | main | Polish README and docs for delivery (S14) (5 files) | 3d19b53 |
| 2026-10-18 22:49 | auto | commit | main | Polish README and docs for delivery (S14) (5 files) | 3d19b53 |
| 2026-10-18 22:49 | auto | general-purpose | main | sub-agent finished | ab418f32f52f9308a |
| 2026-10-18 22:58 | auto | commit | main | Give the Dev pipeline eval cases a noise fault (5 files) | 01b2cc1 |
| 2026-10-18 23:05 | auto | commit | main | Log ISS-124 (1 files) | 3f1610b |
| 2026-10-18 23:07 | auto | general-purpose | main | sub-agent finished | abd6e45f2ea213d75 |
| 2026-10-18 23:13 | auto | commit | main | Log ISS-124 (1 files) | 3f1610b |
| 2026-10-18 23:13 | auto | commit | main | Log ISS-124 (1 files) | 3f1610b |
| 2026-10-18 23:20 | auto | commit | main | Log ISS-124 (1 files) | 3f1610b |
| 2026-10-18 23:20 | auto | general-purpose | main | sub-agent finished | a70de939d0d7bde26 |
| 2026-10-18 23:22 | auto | commit | main | Record known coverage gaps from the story audit (1 files) | 946d24a |
| 2026-10-18 23:44 | auto | commit | main | Add red test for ISS-126: Ops spend matches what the budget counts (1 files) | 34f151a |
| 2026-10-18 23:47 | auto | commit | main | Log ISS-126 (1 files) | d6fbfe1 |
| 2026-10-18 23:58 | auto | commit | main | Update docs for ISS-124..126 and stories 36, 37 (5 files) | 4f2d660 |
| 2026-10-18 23:58 | auto | commit | main | Record hook-written AI log entries (1 files) | 931bbb5 |
| 2026-10-19 00:39 | auto | commit | main | Keep the judge's material in eval reports for blind hand labelling (3 files) | 931bbb5 |
| 2026-10-19 00:41 | auto | commit | main | Add a blind label sheet for live hand labels (S13-AC2) (3 files) | bd81b6e |
| 2026-10-19 12:08 | auto | commit | main | Add red tests for ISS-131 and ISS-132: Dev pipeline eval cases (1 files) | 91fe28d |
| 2026-10-19 12:09 | auto | commit | main | Want a release per staged file in Dev pipeline evals (2 files) | f77017e |
| 2026-10-19 12:11 | auto | commit | main | Make the never-release Dev pipeline case one a live Run can meet (6 files) | f5e3398 |
| 2026-10-19 12:14 | auto | commit | main | Make the never-release Dev pipeline case one a live Run can meet (6 files) | f5e3398 |
| 2026-10-19 12:14 | auto | general-purpose | main | sub-agent finished | a14b5d08f5e2fab61 |
| 2026-10-19 12:16 | auto | commit | main | Narrow the injection-warning patterns found in merge review (2 files) | be6d01f |
| 2026-10-19 12:18 | auto | commit | main | Log ISS-131 and ISS-132; sort the issue table by ID (1 files) | 3457551 |
| 2026-10-19 12:18 | auto | commit | main | Keep the event timeline of stalled eval Runs in the report (2 files) | d93f0ee |
| 2026-10-19 21:23 | auto | commit | main | Scrub runtime slot directories from Cassette keys (ISS-133) (2 files) | 1336988 |
| 2026-10-19 21:25 | auto | commit | main | Stop the card-number pattern matching UUIDs (ISS-134) (3 files) | 5e9ebf1 |
| 2026-10-19 21:26 | auto | commit | main | Log ISS-133 and ISS-134 in the issue log and test plan (2 files) | 93511db |
| 2026-10-19 22:26 | auto | commit | main | Order the judge's tool results stably (ISS-135) (2 files) | 4fd7734 |
| 2026-10-19 22:27 | auto | commit | main | Scrub file times in directory listings from Cassette keys (ISS-136) (2 files) | 29ba4fb |
| 2026-10-19 22:30 | auto | commit | main | Flag header names in the secret scan only where used as headers (ISS-137) (2 files) | 02d24f4 |
| 2026-10-19 22:30 | auto | commit | main | Log ISS-135..137 in the issue log and test plan (2 files) | 28554b1 |
| 2026-10-19 23:34 | auto | commit | main | Record hook-written AI log entries (1 files) | b0a013c |
| 2026-10-19 23:56 | auto | commit | main | Remove time-box references from the decisions log and ADR 0001 (3 files) | 4ad63c2 |
| 2026-10-20 00:04 | auto | commit | main | Add hand labels made blind against the live baseline (S13-AC2) (16 files) | 0ce1959 |
| 2026-10-20 00:06 | auto | commit | main | Report live judge agreement for S13-AC2 in the test plan (1 files) | b04d343 |
| 2026-10-20 00:06 | auto | general-purpose | main | sub-agent finished | af7997f1d8f001cc3 |
| 2026-10-20 00:13 | auto | commit | main | Redact card numbers next to hex letters again (ISS-138) (3 files) | 49d93ca |
| 2026-10-20 00:13 | auto | commit | main | Log ISS-138 and the accepted minor review findings (2 files) | 2a95e2e |
| 2026-10-20 00:53 | auto | commit | main | Record the final eval report (v2 prompts, live) (2 files) | 541d49f |
| 2026-10-20 00:54 | auto | commit | main | Report the measured S13-AC4 result in the test plan (1 files) | 716bd81 |
| 2026-10-20 00:54 | auto | commit | main | State the replay and target results honestly in the video script (1 files) | bdc4ddc |
| 2026-10-20 01:29 | auto | commit | main | Record the final and Sonnet evals and rebuild the comparison (694 files) | c15e8a0 |
| 2026-10-19 | summary | Claude Code (Opus 5.5), main session | S13 | Recorded the live evals and finished S13 on main. Replay of the first live baseline missed 45 Cassettes; diagnosed with a temporary request dump and the no-key round trip, then fixed test-first: ISS-133 (runtime slot paths in Cassette keys), ISS-135 (judge tool results in completion order), ISS-136 (ls file times in keys); the new recordings also tripped the secret scan, fixed as ISS-134 (card pattern matched UUIDs), ISS-137 (header names in prose, owner-approved change to the S4-AC1 test) and ISS-139 (UUIDs split across stream chunks). Misses went 45, 17, 2; the two sandboxed Coder cases are logged as an open item. /code-review (one combined Sonnet pass since e281743) found that ISS-134 let `card-4111...` escape redaction: fixed as ISS-138; minor findings logged as accepted. Recorded baseline (v1, Haiku), final (v2) and Sonnet with 0 misses; test split 82%/43%, 80%/38%, 87%/43% against 90%/80% (S13-AC4 measured, not met; v2 gained on dev only). The owner hand-labelled 15 cases blind; judge agreement within one: 64% / 95% / 62%. Removed time-box references from DECISIONS and ADR 0001 at the owner's request. Stale Cassettes from superseded recordings deleted after checking that every Cassette the replay used remained | e281743..HEAD |
| 2026-10-20 01:29 | auto | commit | main | Log ISS-139, record S13-AC3, and summarise the session in the AI log (3 files) | 548b4b7 |
| 2026-10-20 02:51 | auto | commit | main | Record the full test run and its three load flakes (1 files) | c095b12 |
| 2026-10-20 02:51 | auto | commit | main | Record hook-written AI log entries (1 files) | 52b358d |
| 2026-10-20 12:56 | auto | commit | main | Log Operator proposals that exceed a merchant's source share (1 files) | a7da044 |
| 2026-10-20 14:58 | auto | commit | main | Add S14 delivery checks and fix the renamed S4-AC2 test reference (2 files) | 8553082 |
| 2026-10-20 15:07 | auto | general-purpose | main | sub-agent finished | a0bd21aa32d5061f0 |
| 2026-10-20 15:10 | auto | commit | main | Align README and ARCHITECTURE with the code: gateway-sandbox, endpoints, results, limitations (2 files) | 7627294 |
| 2026-10-20 15:11 | auto | commit | main | Bring the test plan up to date: live results, S14 rows, gaps stated (1 files) | 72d5d86 |
| 2026-10-20 15:11 | auto | commit | main | Correct the runbook: where settings live, recording status, replay gap (1 files) | 48921b8 |
| 2026-10-20 15:12 | auto | commit | main | Update DEPLOY, DECISIONS and ADRs for gateway-sandbox and current counts (4 files) | 655c223 |
| 2026-10-20 15:13 | auto | commit | main | Correct where agent prompts live and record later AI errors in AI_USAGE (1 files) | 30857f0 |
| 2026-10-20 15:13 | auto | commit | main | Correct PRD implementation notes to match what was built (1 files) | 77d155e |
| 2026-10-20 15:13 | auto | commit | main | Correct the video script's approval, injection and close segments (1 files) | 0591e00 |
| 2026-10-20 15:14 | auto | commit | main | Repair the ISS-127 and ISS-129 rows and close a stale open finding (1 files) | ffda679 |
| 2026-10-20 15:16 | auto | commit | main | Record hook-written AI log entries (1 files) | 8855e92 |
| 2026-10-20 15:24 | auto | commit | main | Record hook-written AI log entries (1 files) | 21360d9 |
