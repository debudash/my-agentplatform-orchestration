"""ISS-135: the judge's request changed when parallel tool calls finished in another order, so it never replayed.

Found by: `make eval` after the ISS-133 fix: 16 judge Cassette misses, each on a case whose judge material listed
the same tool results in a different order than the recording (tool_calls come back ordered by created_at).
"""

from evals import judge
from evals.evaluators.base import HandoffObs, Observed, StepObs, ToolCallObs


def _call(step: str, tool: str, evidence_id: str) -> ToolCallObs:
    return ToolCallObs(step_id=step, tool=tool, ok=True, evidence_id=evidence_id, result={"data": {"id": evidence_id}})


def _observed(calls: list[ToolCallObs]) -> Observed:
    return Observed(run_id="r", status="completed", cost_usd=0.01,
                    steps=[StepObs(id="s1", agent="Analyst", status="completed"),
                           StepObs(id="s2", agent="Reviewer", status="completed")],
                    tool_calls=calls,
                    handoffs=[HandoffObs(agent="Analyst", contract="Findings", valid=True,
                                         payload={"summary": "PRV_C is up"})])


RECORDED = _observed([_call("s1", "query_declines", "q-6c06189f"), _call("s1", "get_provider_status", "p-0f623e43"),
                      _call("s2", "compute_stats", "c-11111111")])
REPLAYED = _observed([_call("s1", "get_provider_status", "p-0f623e43"), _call("s1", "query_declines", "q-6c06189f"),
                      _call("s2", "compute_stats", "c-11111111")])


def test_iss135_parallel_tool_call_order_does_not_change_the_judge_request() -> None:
    items = judge.items_to_score("findings-v1", RECORDED)
    bodies = [judge.request_body("findings-v1", {"question": "q"}, o, items, "claude-opus-5-5", cost_limit_usd=0.25)
              for o in (RECORDED, REPLAYED)]
    assert bodies[0] == bodies[1]


def test_iss135_tool_results_keep_step_order() -> None:
    later_step_first = _observed([_call("s2", "compute_stats", "c-00000000"), _call("s1", "query_declines", "q-ffffffff")])
    ids = [r["evidence_id"] for r in judge.material({}, later_step_first, {})["tool_results"]]
    assert ids == ["q-ffffffff", "c-00000000"]
