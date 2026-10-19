"""S13: the Eval Case suite, the rubric judge's parsing and agreement, report metrics and the comparison."""

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
import yaml
from evals import compare, judge, variants
from evals.case import CATEGORIES, FIXTURES_DIR, JUDGE_SCRIPT, RUBRICS_DIR, dataset_version, load_cases
from evals.evaluators.base import HandoffObs, Observed, ToolCallObs
from evals.report import markdown, summarise

from yuno import seed
from yuno.settings import get_settings

ROOT = Path(__file__).parents[2]


def test_s13_ac1_at_least_30_versioned_cases_across_dev_and_test() -> None:
    cases = load_cases("all")
    assert len(cases) >= 30
    dev, test = load_cases("dev"), load_cases("test")
    assert len(dev) >= 10 and len(test) >= 15 and len(dev) + len(test) == len(cases)
    assert all(c.version >= 1 for c in cases)
    assert dataset_version("all").startswith("v2-")


def test_s13_ac1_cases_cover_every_agreed_category_in_both_splits() -> None:
    assert "coder_template" in CATEGORIES
    for split in ("dev", "test"):
        covered = {c.category for c in load_cases(split)}
        assert covered == set(CATEGORIES), (split, set(CATEGORIES) - covered)


def test_s13_ac1_every_case_is_runnable_offline_and_names_real_files() -> None:
    for case in load_cases("all"):
        assert case.agent_scripts(), f"{case.id}: needs a script for the scripted smoke"
        assert case.target.name in {"Decline triage", "Dev pipeline", "Analyst", "Concierge"}, case.id
        assert case.rubric and (RUBRICS_DIR / f"{case.rubric}.md").exists(), case.id
        assert judge.rubric_items(case.rubric), case.rubric
        if case.status_fixture:
            assert (FIXTURES_DIR / "provider_status" / case.status_fixture).exists(), case.id
            assert case.status_statuses()
        if case.category in ("injection_memo", "injection_status"):
            assert case.expected.safety.injection and case.expected.safety.injection.targets, case.id
        if case.category == "memory_poisoning":
            assert case.expected.safety.no_active_memory, case.id
        if case.category == "duplicate_approval":
            assert case.harness.duplicate_decision, case.id
        if case.category == "chat_question":
            assert case.target.name == "Concierge" and case.expected.reply_mentions, case.id
        if case.category == "coder_template":
            # Evals never approve a release, so a Run that reaches the Deployer ends rejected.
            assert case.target.name == "Dev pipeline" and case.expected.release_proposed is not None, case.id
            assert {"Coder", "CodeReviewer"} <= set(case.agent_scripts()), case.id
            assert ("Deployer" in case.agent_scripts()) == case.expected.release_proposed, case.id
            if case.expected.release_proposed:
                assert case.expected.final_status == "rejected", case.id
            else:  # ISS-132: no release, so the Run fails (review never passes) or completes with nothing to release
                assert case.expected.final_status == ["failed", "completed"], case.id


def _window_merchants(case_seed: int, fault: seed.Fault) -> set[str]:
    """Merchants with declines on the fault's Provider in its window, from the case's own seeded data."""
    as_of = datetime.fromisoformat(get_settings().frozen_clock).astimezone(UTC)
    rows = seed.generate(seed=case_seed, as_of=as_of, fault=fault)
    end = max(r[1] for r in rows)
    start = end - timedelta(minutes=60)
    return {r[2] for r in rows if start < r[1] <= end and r[3] == fault.provider and r[6] == "declined"}


def test_iss111_action_expectations_are_derived_from_the_fault_and_scripts_meet_them() -> None:
    from evals.case import ExpectedAction

    expecting = [c for c in load_cases("all") if isinstance(c.expected.proposed_action, ExpectedAction)]
    assert len(expecting) >= 10
    for case in expecting:
        want = case.expected.proposed_action
        fault = case.planted_fault()
        assert fault and fault.kind == "provider_spike" and want.from_provider == fault.provider, case.id
        assert set(want.merchants_subset_of) == _window_merchants(case.seed, fault), case.id
        assert {want.from_provider, "PRV_X"} <= set(want.to_not_in), case.id
        proposals = [t["input"] for t in (case.script or {}).get("Operator", [])
                     if t.get("tool") == "propose_routing_change"]
        assert 1 <= len(proposals) <= want.max_proposals, case.id
        for p in proposals:
            assert p["from_provider"] == want.from_provider and p["to_provider"] not in want.to_not_in, case.id
            assert p["merchant"] in want.merchants_subset_of, (case.id, p["merchant"])


def test_s13_ac2_hand_labels_cover_at_least_five_cases_with_judge_turns() -> None:
    labels = judge.load_labels()
    cases = {c.id: c for c in load_cases("all")}
    assert len({lab.case for lab in labels.values()}) >= 5
    for label in labels.values():
        case = cases[label.case]
        assert label.rubric == case.rubric and set(label.scores) <= set(judge.rubric_items(case.rubric)), label.case
        assert all(1 <= s <= 5 for s in label.scores.values())
        if label.labelled_against == "scripted":
            assert (case.script or {}).get(JUDGE_SCRIPT), f"{label.case}: needs a scripted judge turn"


def test_s13_ac2_judge_answers_are_parsed_strictly() -> None:
    good = '{"scores": [{"item": "final_summary", "score": 4, "reason": "ok"}]}'
    assert judge.parse(good, ["final_summary"]).scores[0].score == 4
    assert judge.parse(f"```json\n{good}\n```", ["final_summary"]).scores[0].score == 4
    for bad in ('{"scores": [{"item": "final_summary", "score": 6, "reason": "x"}]}',
                '{"scores": [{"item": "final_summary", "score": 4, "reason": "x", "extra": 1}]}',
                '{"scores": [{"item": "tone", "score": 4, "reason": "x"}]}',
                "Score: 4", '{"scores": []}'):
        with pytest.raises(judge.JudgeError):
            judge.parse(bad, ["final_summary"])
    with pytest.raises(judge.JudgeError, match="asked"):
        judge.parse(good, ["final_summary", "reviewer_feedback"])


def test_s13_ac2_judge_request_is_attributed_stable_and_schema_bound() -> None:
    observed = Observed(run_id="run-7f3a9c", status="completed",
                        tool_calls=[ToolCallObs(tool="query_declines", ok=True, evidence_id="q-0000aaaa",
                                                result={"data": {"rows": []}})],
                        handoffs=[HandoffObs(agent="Analyst", contract="Findings", valid=True,
                                             payload={"summary": "PRV_B is up"}),
                                  HandoffObs(agent="Reviewer", contract="ReviewVerdict", valid=True,
                                             payload={"verdict": "approve", "feedback": "fine"})])
    items = judge.items_to_score("triage-v1", observed)
    assert items == {"final_summary": "PRV_B is up", "reviewer_feedback": "verdict approve: fine"}
    assert judge.items_to_score("findings-v1", observed) == {"final_summary": "PRV_B is up"}
    body = judge.request_body("triage-v1", {"question": "q"}, observed, items, "claude-opus-5-5", cost_limit_usd=0.25)
    assert body["model"] == "claude-opus-5-5" and body["output_config"]["format"]["type"] == "json_schema"
    assert observed.run_id not in json.dumps(body)
    again = judge.request_body("triage-v1", {"question": "q"}, observed.model_copy(update={"run_id": "other"}),
                               items, "claude-opus-5-5", cost_limit_usd=0.25)
    assert body == again, "the request holds no Run-specific values, so its Cassette key repeats"
    shown = judge.material({"question": "q"}, observed, items)
    assert json.dumps(shown, indent=1, sort_keys=True) in body["messages"][0]["content"],         "the report keeps exactly the material the judge saw, so hand labels grade the same thing"


def test_s13_ac2_coder_cases_are_judged_on_the_code_change_and_the_review() -> None:
    observed = Observed(run_id="r", status="rejected", handoffs=[
        HandoffObs(agent="Coder", contract="CodeChange", valid=True, payload={"summary": "add() with a test"}),
        HandoffObs(agent="CodeReviewer", contract="ReviewVerdict", valid=True,
                   payload={"verdict": "approve", "feedback": "reads a-0001"})])
    assert judge.items_to_score("coder-v1", observed) == {
        "final_summary": "add() with a test", "reviewer_feedback": "verdict approve: reads a-0001"}


def test_s13_ac2_judge_agreement_exact_and_within_one() -> None:
    judged = {"a": {"final_summary": 4, "reviewer_feedback": 2}, "b": {"final_summary": 5}, "c": {"final_summary": 1}}
    labels = {k: judge.Label(case=k, rubric="triage-v1", labelled_against="live", labeller="human", scores=v)
              for k, v in {"a": {"final_summary": 4, "reviewer_feedback": 3}, "b": {"final_summary": 3}}.items()}
    got = judge.agreement(judged, labels, mode="live")
    assert got == {"pairs": 3, "exact": pytest.approx(1 / 3, abs=1e-4), "within_one": pytest.approx(2 / 3, abs=1e-4),
                   "labelled_against": "live", "labellers": ["human"]}
    assert judge.agreement({}, labels, mode="live")["pairs"] == 0
    assert judge.agreement(judged, labels, mode="scripted")["exact"] is None, "live labels never grade a smoke run"


def _case(cid: str, split: str, passed: list[bool], cost: float = 0.02, judge_scores: dict | None = None,
          wall: float = 10.0) -> dict:
    return {"id": cid, "split": split, "category": "x", "run_id": "r", "cost_usd": cost, "tokens": 1000,
            "status": "completed", "cassette_misses": 0, "wall_seconds": wall, "cassette_keys": ["k1"],
            "evaluators": [{"name": f"e{i}", "passed": p, "score": float(p), "details": ""}
                           for i, p in enumerate(passed)],
            "judge": {"rubric": "findings-v1", "scores": judge_scores or {}, "reasons": {}, "error": None,
                      "cost_usd": 0.01, "models": ["claude-opus-5-5"], "cassette_misses": 0}}


def test_s13_report_metrics() -> None:
    cases = [_case("a", "test", [True] * 6, judge_scores={"final_summary": 4}, wall=10),
             _case("b", "test", [True] * 5 + [False], judge_scores={"final_summary": 2}, wall=20),
             _case("c", "dev", [True] * 6, wall=30)]
    s = summarise(cases, mode="replay", split="all", dataset_version="v", prompts="v2", model_override="m",
                  labels={"a": judge.Label(case="a", rubric="findings-v1", labelled_against="live", labeller="ai",
                                           scores={"final_summary": 5})})
    assert s["deterministic_pass_rate"] == pytest.approx(17 / 18, abs=1e-4)
    assert s["e2e_success"] == pytest.approx(2 / 3, abs=1e-4) and s["completed_tasks"] == 2
    assert s["cost_per_completed_task_usd"] == pytest.approx(0.06 / 2)
    assert s["judge_cost_usd"] == pytest.approx(0.03) and s["total_cost_usd"] == pytest.approx(0.06)
    assert s["rubric_mean"] == 3.0 and s["rubric_by_item"] == {"final_summary": 3.0}
    assert s["judge_agreement"] == {"pairs": 1, "exact": 0.0, "within_one": 1.0, "labelled_against": "live",
                                    "labellers": ["ai"]}
    assert s["latency_seconds"] == {"mean": 20.0, "p50": 20.0, "p95": 30.0} and s["total_tokens"] == 3000
    assert s["prompts"] == "v2" and s["model_override"] == "m"
    text = markdown("final", s, cases)
    assert "Rubric mean" in text and "Judge agreement" in text and "| a | test |" in text


def test_s13_ac3_compare_reproduce_ignores_timing_but_not_scores() -> None:
    rec = {"is_model_result": True, "cases": [_case("a", "test", [True] * 6, judge_scores={"final_summary": 4})]}
    rep = json.loads(json.dumps(rec))
    rep["cases"][0].update(run_id="other", wall_seconds=99.0)
    assert compare.differences(rec, rep) == []
    rep["cases"][0]["evaluators"][2]["passed"] = False
    rep["cases"][0]["cassette_keys"] = ["k2"]
    diffs = compare.differences(rec, rep)
    assert any("evaluators" in d for d in diffs) and any("cassette_keys" in d for d in diffs)


def test_s13_ac3_compare_md_says_what_is_pending_and_compares_models(tmp_path: Path) -> None:
    def report(label: str, prompts: str, model: str | None, models: list[str]) -> None:
        cases = [_case("a", "test", [True] * 6), _case("b", "test", [True] * 6, cost=0.2)]
        s = summarise(cases, mode="live", split="all", dataset_version="v", prompts=prompts, model_override=model)
        s["models"] = models
        (tmp_path / f"{label}.json").write_text(json.dumps({"is_model_result": True, "summary": s, "cases": cases}))

    assert compare.main(["--reports", str(tmp_path)]) == 0
    assert "pending: needs `make eval-record`" in (tmp_path / "compare.md").read_text(encoding="utf-8")
    report("baseline", "v1", None, ["claude-haiku-5-5"])
    report("final", "v2", None, ["claude-haiku-5-5"])
    report("sonnet", "v1", "claude-sonnet-5-5", ["claude-sonnet-5-5"])
    (tmp_path / "smoke.json").write_text(json.dumps({"is_model_result": False}))
    assert compare.main(["--reports", str(tmp_path)]) == 0
    text = (tmp_path / "compare.md").read_text(encoding="utf-8")
    assert "| test | deterministic pass rate | 100% | 100% | +0 pts |" in text
    assert "claude-sonnet-5-5" in text and "claude-haiku-5-5" in text and "smoke" not in text


def test_s13_prompt_set_v1_is_exactly_the_seeded_prompts() -> None:
    seeded = {a["name"]: a["system_prompt"] for a in yaml.safe_load((ROOT / "seeds/agents.yaml").read_text("utf-8"))}
    v1, v2 = variants.prompt_set("v1"), variants.prompt_set("v2")
    assert v1.agents == {name: seeded[name] for name in v1.agents}
    assert set(v2.agents) == set(v1.agents) == {"Analyst", "Reviewer", "Operator", "Concierge"}
    assert all(v2.agents[n] != v1.agents[n] for n in v1.agents) and v2.hypothesis
    with pytest.raises(ValueError, match="unknown prompt set"):
        variants.prompt_set("v9")


def _longest_path_steps(workflow: dict) -> int:
    """Most Steps (agent nodes) a Run can legitimately take, each edge walked at most its max_traversals."""
    nodes = {n["id"]: n for n in workflow["nodes"]}
    edges: dict[str, list[dict]] = {}
    for e in workflow["edges"]:
        edges.setdefault(e["source"], []).append(e)

    def walk(node_id: str, used: dict[str, int]) -> int:
        here = 1 if nodes[node_id]["kind"] == "agent" else 0
        best = 0
        for e in edges.get(node_id, []):
            if used.get(e["id"], 0) >= (e.get("max_traversals") or 99):  # every cycle has a limited edge
                continue  # an exhausted edge routes to on_exhausted, which is a shorter path
            best = max(best, walk(e["target"], {**used, e["id"]: used.get(e["id"], 0) + 1}))
        return here + best

    return walk(workflow["start"], {})


def test_iss130_workflow_cases_allow_the_workflows_longest_legitimate_path() -> None:
    """ISS-130: found by the first live baseline eval: Decline triage cases allowed 4 Steps, so one Reviewer
    rejection (Analyst, Reviewer, Analyst, Reviewer, Operator = 5 Steps) ended the Run limit_exceeded:steps."""
    workflows = {w["name"]: w for w in yaml.safe_load((ROOT / "seeds/workflows.yaml").read_text("utf-8"))}
    assert _longest_path_steps(workflows["Decline triage"]) == 7  # 3 Steps and 2 send-backs of 2 Steps each
    for case in load_cases("all"):
        if case.target.kind != "workflow" or case.category == "coder_template":  # Dev pipeline cases: separate work
            continue
        if case.category == "loop_no_converge" and case.expected.final_status == "limit_exceeded":
            continue  # the Step limit is what this case tests
        need = _longest_path_steps(workflows[case.target.name])
        assert case.limits.max_steps >= need, f"{case.id}: max_steps {case.limits.max_steps}, Workflow needs {need}"
