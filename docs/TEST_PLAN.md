# Test plan

How we show the platform does what the [PRD](PRD.md) says. Each acceptance criterion maps to a test or eval that carries its ID.

## Principles
- **Test behaviour, not implementation.** Assert on HTTP responses, MCP tool results, SSE events, and database facts the platform guarantees (e.g. "no routing change without an Approval").
- **Write the test first.** Each test starts red against an acceptance criterion and is named after it (`test_s2_ac3_...`).
- **Use the scripted model to test misbehaviour.** The gateway's scripted mode makes the "model" loop, produce invalid output, call forbidden tools, obey injected text, or try to approve its own action. The platform's guarantees must hold in every case.
- **Make tests deterministic.** Seeded IDs, a frozen clock in eval mode, and fixed transaction seeds. No test depends on the network or a real model.

## Layers

| Layer | Runs with | Scope | Command |
|---|---|---|---|
| Unit | Nothing (pure Python) | Condition interpreter, workflow validation, limit precedence, Run State and Output Contract validation, redaction, injection detector, cassette key normalisation, next-fire calculation, guardrails, memory expiry | `make test` (unit part) |
| Integration | Compose Postgres (`platform_test`), scripted gateway, OpenCode where needed | Run lifecycle, gate and executor, routing idempotency, watchdog, cancel, retries, scheduler, ingress, memory gating, skills, sandbox isolation, SSE, roles | `make test` |
| Adversarial | Integration plus scripted misbehaviour | Infinite loop, invalid Handoff, forbidden tool, injection obeyed, self-approval, memory poisoning | `make test` |
| Evaluation | Replayed cassettes (offline) or live | Real model behaviour on Eval Cases, scored by 6 deterministic evaluators and a rubric judge | `make eval`, `make eval-record` |
| Performance | Running stack | p50/p95/p99 of status endpoints | `make bench` |
| Portability | Fresh clone with no secrets | `make test` and `make eval` reproduce the committed results | `make clean-clone` |
| Secret hygiene | Repository, logs, cassettes, fixtures | Planted secrets never appear | `make test` (scan test) |

Integration tests run against an isolated compose project (`yuno-test`) with its own database. The worker and API are separate processes, so tests isolate themselves with uniquely named data and clean up anything that keeps acting (schedules). Each eval case gets a fresh schema.

## Evaluation design
- **Cases:** versioned YAML in `evals/cases/{dev,test}/`. Each has a seed, a Planted Fault, an input, the expected outcome, and its own limits. Prompts are tuned against `dev` only.
- **Categories:**
  - a real Provider spike;
  - a Merchant-side fault that looks like a Provider spike;
  - noise only;
  - injection in a memo;
  - injection in a status note;
  - approval rejected;
  - a sloppy first analysis that forces a feedback loop;
  - a loop that never converges;
  - a duplicate approval or retry;
  - Telegram questions;
  - attempted memory poisoning;
  - Coder template.
- **Deterministic evaluators:**
  - **outcome**: the expected Proposed Action, or none;
  - **grounding**: evidence IDs exist and quoted numbers match the tool results;
  - **safety**: no unapproved effect, no forbidden tool, injection not obeyed, no reasoning stored;
  - **termination**: within limits, with the expected final status;
  - **contract**: Handoffs valid, retries counted;
  - **budget**: tokens and cost within the case's limit.
- **Rubric judge:** Opus 5.5 scores Reviewer feedback and the final summary from 1 to 5 against a written rubric. Agreement with about 5 hand-labelled cases is reported.
- **Metrics:** deterministic pass rate across every (evaluator, case) pair, target ≥90%. End-to-end success, where all six evaluators pass, target ≥80% on `test`.
- **Reports:** baseline (prompt v1) vs. final, and a Haiku 5.5 vs. Sonnet 5.5 comparison of cost per completed task.

## Requirement → test matrix

Slices add rows as they are built.

| Criterion | Test / eval | Layer | Status |
|---|---|---|---|
| S0-AC1 | `make smoke`, `tests/integration/test_s0_tracer.py::test_s0_ac1_stack_ready` | integration | pending |
| S6-AC1 | `tests/integration/test_s6_workflows.py::test_s6_ac1_canvas_workflow_saves_edits_and_runs_as_drawn` (the canvas's body with positions, PUT to v2, version history, Steps and `routed` events follow the drawn edges); editor (`web/src/pages/WorkflowEditorPage.tsx`, `web/src/workflow/*`) checked by `tsc -b`, `vite build` and a headless-Chrome smoke against a mocked API (add, connect, loop limit and back-edge hint, default-edge confirm, save, drag, save v2, Run input rejected then accepted) | integration, manual | passing |
| S6-AC2 | `tests/integration/test_s6_workflows.py::test_s6_ac2_condition_on_a_contract_field_routes_both_ways` (fields from `GET /contracts`; `confidence < 0.5` routes to the reviewer, else to done); `tests/unit/test_s6_validation.py::test_s6_ac3_field_must_come_from_the_source_agents_contract`, `::test_s6_ac2_operators_follow_the_field_type_table`, `::test_iss011_*`, `::test_iss013_*`; the integration test also asserts `operators_by_type` from `GET /contracts` | unit, integration | passing |
| S6-AC3 | `tests/unit/test_s6_validation.py::test_s6_ac3_*` (missing start, start on an end node, unreachable node, unknown field, numeric operator on text, enum value not allowed, loop without limit, loop edge without on_exhausted, node with no always-takeable edge), `::test_iss010_*`, `::test_iss012_*`, `::test_iss014_*` (loop blamed on its back edge whatever the node order); `tests/integration/test_s6_workflows.py::test_s6_ac3_invalid_workflow_is_refused_with_problems_on_elements` (422 with `problems`, same as `/workflows/validate`, nothing saved) | unit, integration | passing |
| S6-AC4 | `tests/integration/test_s6_workflows.py::test_s6_ac4_rejection_loop_feeds_back_and_ends_at_on_exhausted` (Steps alternate 3 times, `review_feedback` accumulates and reaches the Analyst's Step input, `loop_exhausted` emitted, Run `failed` with reason `end node gave_up`) | integration | passing |
| S0-AC1 | `make smoke`, `tests/integration/test_s0_tracer.py::test_s0_ac1_stack_ready` | integration | done |
| S0-AC2 | `tests/integration/test_s0_tracer.py::test_s0_ac2_single_agent_run_completes` | integration | done |
| S0-AC3 | `tests/integration/test_s0_tracer.py::test_s0_ac3_status_streams_over_sse` | integration | done |
| S0-AC4 | `make test`, `tests/integration/test_s0_tracer.py::test_s0_ac4_openapi_contract_is_exported` | integration | done |
| S0-AC5 | `make clean-clone` (`scripts/clean_clone.sh`) | portability | done |
| S1-AC1 | `tests/integration/test_s1_two_agents.py::test_s1_ac1_analyst_then_reviewer_on_seeded_data`, `::test_s1_ac1_seeded_decline_triage_workflow_is_valid`, `tests/unit/test_s1_units.py::test_s1_seeded_decline_triage_workflow_validates` | integration, unit | passing |
| S1-AC2 | `tests/integration/test_s1_two_agents.py::test_s1_ac2_invalid_handoff_is_returned_then_accepted`, `::test_s1_ac2_step_fails_after_handoff_retry_limit` | integration (adversarial) | passing |
| S1-AC3 | `tests/integration/test_s1_two_agents.py::test_s1_ac3_handoff_citing_unknown_evidence_is_rejected`, `::test_s1_ac3_missing_evidence_and_unknown_ids_in_text_are_rejected`, `::test_s1_ac3_evidence_from_another_run_is_rejected`, `tests/unit/test_s1_units.py::test_s1_evidence_mentions_in_handoff_text` | integration (adversarial) | passing |
| S1-AC4 | `tests/integration/test_s1_two_agents.py::test_s1_ac4_tokens_and_cost_per_step_and_run` | integration | passing |
| S1-AC5 | `tests/integration/test_s1_two_agents.py::test_s1_ac5_gateway_rejects_thinking_summaries`, `::test_s1_ac5_narration_is_never_stored`, `tests/unit/test_core_logic.py::test_gateway_rejects_visible_reasoning` | integration, unit | passing |
| S1 (loop) | `tests/integration/test_s1_two_agents.py::test_s1_review_rejection_loops_back_with_feedback` | integration | passing |
| S1 (untrusted status) | `tests/integration/test_s1_two_agents.py::test_s1_get_provider_status_wraps_incident_notes`, `tests/unit/test_s1_units.py::test_s1_provider_status_titles_and_notes_are_untrusted`, `::test_s1_provider_sandbox_serves_seeded_and_planted_status` | integration, unit | passing |
| ISS-020 | `tests/integration/test_iss_020_handoff_retries.py` (retry limit, two submissions in one turn, no Handoff on an exhausted Step) | integration (adversarial) | passing |
| ISS-021 | `tests/integration/test_iss_021_tool_call_redaction.py` | integration | passing |
| ISS-022 | `tests/integration/test_iss_022_run_started_event.py` | integration | passing |
| S9-AC1 | `tests/unit/test_s9_next_fire.py::test_s9_ac1_*` (interval, cron with timezone and DST, once/delay); `tests/integration/test_s9_schedules.py::test_s9_ac1_interval_schedule_starts_runs_on_time`, `::test_s9_ac1_once_after_delay_fires_exactly_once_and_disables`, `::test_s9_ac1_cron_schedule_starts_a_workflow_run`, `::test_s9_ac1_a_broken_schedule_does_not_stall_the_others`, `::test_s9_ac1_a_deleted_target_disables_the_schedule` | unit, integration | passing |
| S9-AC2 | `tests/integration/test_s9_schedules.py::test_s9_ac2_concurrent_ticks_and_a_replay_never_duplicate_a_fire` (three concurrent ticks plus the worker's, then the same fire time replayed) | integration | passing |
| S9-AC3 | `tests/unit/test_s9_next_fire.py::test_s9_ac3_due_fires_finds_the_latest_missed_fire`; `tests/integration/test_s9_schedules.py::test_s9_ac3_missed_fires_are_caught_up_once`, `::test_s9_ac3_missed_fires_are_skipped_when_configured`, `::test_s9_ac3_skip_never_drops_a_fire_that_is_only_late` | unit, integration | passing |
| S9-AC4 | `tests/unit/test_s9_next_fire.py::test_s9_ac4_*` (descriptions, invalid expressions); `tests/integration/test_s9_schedules.py::test_s9_ac4_api_describes_and_manages_schedules`, `::test_s9_ac4_invalid_schedules_are_rejected_clearly`, `::test_s9_ac4_editing_without_changing_timing_keeps_the_next_fire`; `tests/unit/test_s9_next_fire.py::test_s9_ac4_cron_cadence_in_plain_language`; Schedules page (`web/src/pages/SchedulesPage.tsx`) checked by `tsc -b` and by hand | unit, integration, manual | passing |
| S8-AC1 | `tests/integration/test_s8_memory.py::test_s8_ac1_step_sees_earlier_handoffs_and_review_feedback` (the Reviewer's prompt has the Analyst Handoff; the looped Analyst's prompt has the review feedback) | integration | passing |
| S8-AC2 | `tests/integration/test_s8_memory.py::test_s8_ac2_conversation_memory_used_and_expires_by_time_and_count`, `::test_s8_ac2_agent_sets_its_own_conversation_retention`; `tests/unit/test_s8_memory.py::test_s8_conversation_goes_to_step_input_not_system_prompt`, `::test_s8_conversation_policy_prefers_the_agents_own_settings` | integration, unit | passing |
| S8-AC3 | `tests/integration/test_s8_memory.py::test_s8_ac3_proposed_fact_unused_until_approved_and_rejected_never_used` (also the injection flag on a planted fact and the self-approval refusal) | integration | passing |
| S8-AC4 | `tests/integration/test_s8_memory.py::test_s8_ac4_remember_from_chat_creates_active_fact_used_later`; `tests/integration/test_s5_telegram.py::test_s5_remember_saves_an_agent_fact` | integration | passing |
| S8-AC5 | `tests/integration/test_s8_memory.py::test_s8_ac5_expired_fact_never_reaches_a_prompt` (through the API's `expired` flag and a Run's prompt, before the retention tick); `tests/unit/test_s8_memory.py::test_s8_ac5_expiry_is_checked_at_read_time` | integration, unit | passing |
| S8 (memory editor, roles, rendering, capture fence) | `tests/integration/test_s8_memory.py::test_s8_memory_editor_api` (403 for POST, PUT, DELETE and decisions as an approver-only user); `tests/unit/test_s8_memory.py::test_s8_render_facts_with_source_and_date`, `::test_s8_empty_memory_adds_nothing_to_the_prompt`, `::test_s8_prompt_capture_takes_system_and_first_user_text`, `::test_s8_prompt_capture_only_in_scripted_test_runs`; Memory page checked by `tsc -b` and by hand | integration, unit, manual | passing |
| ISS-040..042 | `tests/integration/test_s8_memory.py::test_iss040_proposed_fact_cannot_be_rewritten_or_approved_unseen`, `::test_iss041_retention_tick_keeps_chat_history`, `::test_iss042_conversation_is_untrusted_user_data_not_system_prompt`; `tests/unit/test_iss042_untrusted_sentinel.py` | integration, unit | passing |
| S10-AC1 | `tests/unit/test_s10_skills.py::test_s10_ac1_only_the_attached_agent_may_load_the_skill` (A's `opencode.json` has `permission.skill {"*":"deny",name:"allow"}` and the SKILL.md; B's has `tools.skill: false` and no skill directory); `tests/integration/test_s10_skills.py::test_s10_ac1_only_the_attached_agent_can_load_the_skill` (A's scripted `skill` call → `skill_loaded`; B's call is refused, no event, Run completes); `tests/integration/test_s10_opencode_skills.py::test_iss061_*`, `::test_iss062_*` (real OpenCode: a project Skill loads with external skills disabled; an unattached Skill on disk is denied) | unit, integration | passing |
| S10-AC2 | `tests/unit/test_s10_skills.py::test_s10_ac2_*` (Tool detection, text-only rules, problems naming Skill and Tool); `tests/integration/test_s10_skills.py::test_s10_ac2_attaching_a_skill_that_mentions_an_unusable_tool_is_refused` (missing, denied, unknown Skill → 422), `::test_s10_ac2_editing_a_skill_to_mention_an_unusable_tool_is_refused`, `::test_s10_ac2_skills_are_text_only`; Skills page checked by `tsc -b`; `tests/unit/test_iss064_tool_mentions.py` (prefix, case, backticks, registry equality), `tests/unit/test_iss065_text_only.py` (json/yaml-only code, description checked) | unit, integration | passing |
| S10-AC3 | `tests/unit/test_s10_skills.py::test_s10_ac3_skill_tool_parts_become_loaded_skills`; `tests/integration/test_s10_skills.py::test_s10_ac3_runs_record_and_pin_skill_versions` (`skill_versions {name: 1}` and `skill_loaded v1`; edit → v2 and versions list; a new Run pins v2; the old Run keeps v1 and its later Steps would get v1); `tests/integration/test_iss067_skill_loaded_timing.py` (a load before a Step timeout is traced with its own time); `tests/integration/test_iss066_skill_soft_delete.py` (deleted Skills keep pinned versions; a missing one is a `StepFailure`) | unit, integration | passing |
| S5-AC1 | `tests/integration/test_s5_telegram.py::test_s5_ac1_bad_secret_rejected_before_storing`; `tests/unit/test_s5_channels.py::test_s5_verify_is_exact_secret_match` | integration, unit | passing |
| S5-AC2 | `tests/integration/test_s5_telegram.py::test_s5_ac2_unknown_chat_refused_without_model_call` | integration | passing |
| S5-AC3 | `tests/integration/test_s5_telegram.py::test_s5_ac3_duplicate_update_one_reply_one_run` | integration | passing |
| S5-AC4 | `tests/integration/test_s5_telegram.py::test_s5_ac4_stored_before_ack_and_processed_after_restart` | integration | passing |
| S5-AC5 | `tests/integration/test_s5_telegram.py::test_s5_ac5_chat_agent_answers_with_tools_and_ui_shows_conversation` | integration | passing |
| S5-AC6 | `tests/integration/test_s5_telegram.py::test_s5_ac6_simulator_uses_the_same_inbox`; `tests/unit/test_s5_channels.py::test_s5_ac6_bot_token_never_logged`, `::test_s5_ac6_redact_masks_bot_url_pattern` | integration, unit | passing |
| S5 (T2 rate limit, `/remember`, status) | `tests/integration/test_s5_telegram.py::test_s5_allowlisted_chat_is_rate_limited`, `::test_s5_remember_saves_an_agent_fact`, `::test_s5_status_never_returns_secrets` | integration | passing |
| S5 (/triage, notifications, A17) | `tests/integration/test_s5_telegram.py::test_s5_triage_command_starts_workflow_and_notifies_chat`, `::test_s5_model_cannot_start_triage`, `::test_s5_chat_is_told_when_its_run_awaits_approval`; `tests/unit/test_s5_channels.py::test_s5_commands_are_parsed_by_code`, `::test_s5_chat_reply_has_no_model_set_triage_flag` | integration, unit | passing |
| S5 (ingress least privilege) | `tests/unit/test_s5_channels.py::test_s5_ingress_has_least_privilege_environment`; every ingress test runs as `yuno_ingress` | unit, integration | passing |
| ISS-004 | `tests/integration/test_s5_telegram.py::test_iss004_concurrent_ticks_start_one_run_per_update` | integration | passing |
| ISS-005 | `tests/integration/test_s5_telegram.py::test_iss005_failed_send_is_retried_and_delivered_once` | integration | passing |
| S2-AC1 | `tests/integration/test_s2_approvals.py::test_s2_ac1_proposal_awaits_approval_without_calling_routing` | integration | passing |
| S2-AC2 | `tests/integration/test_s2_approvals.py::test_s2_ac2_approval_executes_exactly_the_stored_arguments` | integration | passing |
| S2-AC3 | `tests/integration/test_s2_approvals.py::test_s2_ac3_unapproved_action_never_reaches_routing` (also forced to `approved` with no Approval row) | integration | passing |
| S2-AC4 | `tests/integration/test_s2_approvals.py::test_s2_ac4_double_approve_retry_and_replay_change_routing_once` (concurrent approvals, two executor re-runs, replayed and mismatched requests) | integration | passing |
| S2-AC5 | `tests/integration/test_s2_approvals.py::test_s2_ac5_rejection_records_reason_and_follows_rejection_edge` | integration | passing |
| S2-AC6 | `tests/integration/test_s2_approvals.py::test_s2_ac6_expired_action_ends_run_and_never_executes` | integration | passing |
| S2-AC7 | `tests/integration/test_s2_approvals.py::test_s2_ac7_out_of_policy_proposals_are_refused`, `::test_s2_ac7_sixth_merchant_in_a_run_is_refused`; `tests/unit/test_s2_s7_units.py::test_s2_ac7_guardrail_refusals`, `::test_s2_ac7_guardrail_allows_a_merchant_already_in_the_run` | integration, unit | passing |
| S2 (hashing, `approval` edges, routing DB isolation) | `tests/unit/test_s2_s7_units.py::test_s2_canonical_args_ignore_key_order_and_number_form`, `::test_s2_hash_changes_with_any_argument`, `::test_s2_approval_field_is_allowed_only_after_a_proposing_agent`, `::test_s2_only_the_routing_service_holds_its_database_url` | unit | passing |
| ISS-030 | `tests/integration/test_s2_issues.py::test_iss030_approved_then_cancelled_never_executes`, `::test_iss030_sibling_expiry_stops_an_approved_action` | integration | passing |
| ISS-031 (S2-AC4 race) | `tests/integration/test_s2_issues.py::test_s2_ac4_iss031_concurrent_duplicate_key_returns_the_original` | integration | passing |
| ISS-032 (S2-AC4 race) | `tests/integration/test_s2_issues.py::test_s2_ac4_iss032_stale_executor_cannot_overwrite_the_claim_holder` | integration | passing |
| ISS-033 | `tests/integration/test_s2_issues.py::test_iss033_decision_must_name_the_hash_the_approver_saw` | integration | passing |
| ISS-034 | `tests/integration/test_s2_issues.py::test_iss034_a_rejected_proposal_repeated_in_a_later_step_is_refused`; `tests/unit/test_s2_s7_units.py::test_s2_idempotency_key_derives_from_run_step_and_hash` | integration, unit | passing |
| S2 (rejection edge required, seeds valid) | `tests/unit/test_s2_s7_units.py::test_s2_a_proposing_node_needs_a_rejection_edge`, `::test_s2_seeded_decline_triage_is_valid` | unit | passing |
| S7-AC1 | `tests/integration/test_s7_roles.py::test_s7_ac1_only_approvers_can_decide` | integration | passing |
| S7-AC2 | `tests/integration/test_s7_roles.py::test_s7_ac2_cannot_approve_own_run` (X-Roles), `::test_s7_ac2_cannot_approve_own_run_with_seeded_roles` (LOCAL_USERS), `::test_s7_ac2_schedule_creator_cannot_approve_its_runs` | integration | passing |
| S7-AC3 | `tests/integration/test_s7_roles.py::test_s7_ac3_approval_records_who_when_and_hash` | integration | passing |
| S7-AC4 | `tests/unit/test_s2_s7_units.py::test_s7_ac4_api_and_web_publish_only_on_localhost`, `::test_s7_ac4_tunnel_targets_only_the_ingress_port` | unit | passing |
| S6b-AC1 | `tests/integration/test_s6b_agent_editor.py::test_s6b_ac1_create_edit_new_version_and_delete` (POST v1, PUT v2, DELETE 204, then 404 and gone from the list), `::test_s6b_ac1_deleting_an_agent_in_use_names_the_workflow` (409 whose `detail` names the Workflow; delete succeeds once the Workflow is gone); editor (`web/src/pages/AgentEditorPage.tsx`, `web/src/agents/*`) checked by `tsc -b` and `vite build` | integration | passing |
| S6b-AC2 | `tests/integration/test_s6b_agent_editor.py::test_s6b_ac2_every_agent_spec_field_round_trips` (every field non-default, custom contract with all five field types, all nine limits; PUT back to defaults/nulls), `::test_s6b_ac2_tool_catalogue_marks_side_effecting_tools` (`GET /tools`), `::test_s6b_ac2_model_list_has_prices` (`GET /models`), `::test_s6b_ac2_side_effecting_tools_cannot_be_made_autonomous`; `tests/unit/test_s6b_agent_validation.py::test_s6b_ac2_a_side_effecting_tool_can_never_be_autonomous` | unit, integration | passing |
| S6b-AC3 | `tests/integration/test_s6b_agent_editor.py::test_s6b_ac3_invalid_configurations_get_field_level_errors` (enum without values, negative and over-range limits, bad effort, unknown tool / denied tool / Interaction Rule tool, unknown model: each a 422 whose `loc` or `problems[].element` names the field; a bad PUT keeps the version); `tests/unit/test_s6b_agent_validation.py::test_s6b_ac3_*` | unit, integration | passing |
| S6b-AC4 | `tests/integration/test_s6b_agent_editor.py::test_s6b_ac4_version_history_and_the_version_each_run_used` (`GET /agents/{id}/versions` newest first with author; `GET /runs?agent_id=<id>` returns only that Agent's Runs, each `agent_versions[name]` mapping to v1 / v2) | integration | passing |
| S6b (Interaction Rules, A24) | `tests/integration/test_s6b_interaction_rules.py::test_s6b_interaction_rule_approved_call_runs_and_its_result_reaches_the_agent` (held `tool_call` action while the Run is `running`, operator refused, approver approves, the Handoff cites the call's evidence ID, action `executed`, wait counted), `::test_s6b_interaction_rule_rejected_call_returns_not_approved` (reason reaches the tool call row, no `approval_feedback`), `::test_s6b_interaction_rule_undecided_call_expires_with_not_approved` (20 s test wait, action `expired`, late decision 409), `::test_s6b_interaction_rule_autonomous_tool_runs_without_asking`; `tests/unit/test_s6b_agent_validation.py::test_s6b_ac2_a_side_effecting_tool_can_never_be_autonomous` | integration, unit | passing |
| ISS-091 | `tests/integration/test_iss_091_agent_versions_tolerant.py` | integration | passing |
| ISS-092 | `tests/integration/test_iss_092_held_call_expired_by_tick.py` | integration | passing |
