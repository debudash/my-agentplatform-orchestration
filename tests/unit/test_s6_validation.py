"""S6-AC3: saving is blocked for each kind of broken Workflow, and the problem names the offending element."""

from typing import Any

from yuno.domain.models import BUILTIN_CONTRACTS, AgentSpec, WorkflowSpec
from yuno.orchestrator.validation import validate_workflow

AGENTS = {"Analyst": AgentSpec(name="Analyst", output_contract=BUILTIN_CONTRACTS["Findings"]),
          "Reviewer": AgentSpec(name="Reviewer", output_contract=BUILTIN_CONTRACTS["ReviewVerdict"])}


def _cond(field: str, op: str, value: Any = None) -> dict[str, Any]:
    return {"mode": "all", "predicates": [{"field": field, "op": op, "value": value}]}


def _triage(**changes: Any) -> dict[str, Any]:
    """A valid Analyst -> Reviewer loop; `edge_<id>` / `node_<id>` keys patch one element."""
    spec: dict[str, Any] = {
        "name": "t", "start": "analyst",
        "nodes": [{"id": "analyst", "agent": "Analyst"}, {"id": "review", "agent": "Reviewer"},
                  {"id": "done", "kind": "end", "end_status": "completed"},
                  {"id": "fail", "kind": "end", "end_status": "failed"}],
        "edges": [{"id": "a2r", "source": "analyst", "target": "review", "is_default": True},
                  {"id": "back", "source": "review", "target": "analyst", "max_traversals": 2,
                   "on_exhausted": "fail", "condition": _cond("verdict", "==", "reject")},
                  {"id": "ok", "source": "review", "target": "done", "is_default": True}]}
    for key, patch in changes.items():
        kind, _, element_id = key.partition("_")
        if kind in ("edge", "node"):
            items = spec[f"{kind}s"]
            target = next(x for x in items if x["id"] == element_id)
            if patch is None:
                items.remove(target)
            else:
                target.update(patch)
        else:
            spec[key] = patch
    return spec


def problems(spec: dict[str, Any]) -> list[tuple[str, str]]:
    return [(p.element, p.message) for p in validate_workflow(WorkflowSpec.model_validate(spec), AGENTS)]


def elements(spec: dict[str, Any]) -> set[str]:
    return {e for e, _ in problems(spec)}


def test_s6_ac3_the_reference_workflow_is_valid() -> None:
    assert problems(_triage()) == []


def test_s6_ac3_missing_start_is_reported_on_the_workflow() -> None:
    found = problems(_triage(start=""))
    assert ("workflow" in {e for e, _ in found}) and any("start" in m for _, m in found)
    assert "workflow" in elements(_triage(start="ghost"))


def test_s6_ac3_start_on_an_end_node_is_reported_on_that_node() -> None:
    assert "node:done" in elements(_triage(start="done"))


def test_s6_ac3_unreachable_node_is_reported_on_that_node() -> None:
    spec = _triage()
    spec["nodes"].append({"id": "orphan", "agent": "Analyst"})
    spec["edges"].append({"id": "o2d", "source": "orphan", "target": "done", "is_default": True})
    found = problems(spec)
    assert ("node:orphan", "node is unreachable from the start") in found
    assert {e for e, _ in found} == {"node:orphan"}


def test_s6_ac3_unknown_field_is_reported_on_the_edge() -> None:
    found = problems(_triage(edge_back={"condition": _cond("nope", "==", "x")}))
    assert [e for e, _ in found] == ["edge:back"] and "not in ReviewVerdict" in found[0][1]


def test_s6_ac3_field_must_come_from_the_source_agents_contract() -> None:
    # `confidence` is a Findings field, but this edge leaves the Reviewer.
    assert elements(_triage(edge_back={"condition": _cond("confidence", "<", 0.5)})) == {"edge:back"}


def test_s6_ac3_numeric_operator_on_a_text_field_is_reported_on_the_edge() -> None:
    found = problems(_triage(edge_back={"condition": _cond("feedback", "<", 3)}))
    assert [e for e, _ in found] == ["edge:back"] and "number" in found[0][1]


def test_s6_ac3_enum_value_not_allowed_is_reported_on_the_edge() -> None:
    found = problems(_triage(edge_back={"condition": _cond("verdict", "==", "maybe")}))
    assert [e for e, _ in found] == ["edge:back"] and "is not one of" in found[0][1]


def test_s6_ac3_loop_with_no_limit_is_reported_on_the_closing_edge() -> None:
    found = problems(_triage(edge_back={"max_traversals": None, "on_exhausted": None}))
    assert [(e, m) for e, m in found if e.startswith("edge:")] == [
        ("edge:back", "this edge closes a loop with no limit; set max_traversals")]


def test_s6_ac3_loop_edge_without_on_exhausted_is_reported_on_the_edge() -> None:
    found = problems(_triage(edge_back={"on_exhausted": None}))
    assert ("edge:back", "loop edge needs an on_exhausted target") in found
    assert [e for e, _ in found if e.startswith("edge:")] == ["edge:back"]


def test_s6_ac3_agent_node_with_no_always_takeable_edge_is_reported_on_the_node() -> None:
    # The Reviewer's only other edge becomes conditional, so an `approve` would have nowhere to go.
    found = problems(_triage(edge_ok={"is_default": False, "condition": _cond("verdict", "==", "approve")}))
    assert [e for e, _ in found] == ["node:review"] and "default" in found[0][1]


def test_s6_ac3_agent_node_with_no_edge_at_all_is_reported_on_the_node() -> None:
    assert "node:analyst" in elements(_triage(edge_a2r=None))


def test_iss010_enum_in_values_must_be_allowed() -> None:
    """ISS-010: `in` on an enum field accepted values outside enum_values. Found by: S6 validation tests."""
    found = problems(_triage(edge_back={"condition": _cond("verdict", "in", ["reject", "maybe"])}))
    assert [e for e, _ in found] == ["edge:back"] and "'maybe'" in found[0][1]
    assert elements(_triage(edge_back={"condition": _cond("verdict", "in", "reject")})) == {"edge:back"}
    assert problems(_triage(edge_back={"condition": _cond("verdict", "in", ["reject"])})) == []


def test_iss012_on_exhausted_must_leave_the_loop() -> None:
    """ISS-012: on_exhausted pointing back into the loop made the limit meaningless. Found by: S6 validation tests."""
    found = problems(_triage(edge_back={"on_exhausted": "analyst"}))
    assert [e for e, _ in found if e.startswith("edge:")] == ["edge:back"]
    assert "back into the loop" in next(m for e, m in found if e == "edge:back")
    assert problems(_triage(edge_back={"on_exhausted": "done"})) == [("node:fail", "node is unreachable from the start")]


def _analyst_branch(field: str, op: str, value: Any) -> dict[str, Any]:
    """The Analyst gets a conditional edge straight to `done` ahead of its default edge."""
    spec = _triage()
    spec["edges"].append({"id": "fast", "source": "analyst", "target": "done", "condition": _cond(field, op, value)})
    return spec


def test_iss011_predicate_values_must_match_the_field_type() -> None:
    """ISS-011: `confidence < "high"` saved and could never match. Found by: S6 validation tests."""
    assert elements(_analyst_branch("confidence", "<", "high")) == {"edge:fast"}
    assert elements(_analyst_branch("confidence", "==", "0.5")) == {"edge:fast"}
    assert elements(_analyst_branch("affected_merchants.length", ">=", None)) == {"edge:fast"}
    assert problems(_analyst_branch("confidence", "<", 0.5)) == []
    assert problems(_analyst_branch("affected_merchants.length", ">=", 2)) == []
    assert problems(_analyst_branch("summary", "is_empty", None)) == []
    agents = {**AGENTS, "Proposer": AgentSpec(name="Proposer", output_contract=BUILTIN_CONTRACTS["ActionProposal"])}
    spec = _analyst_branch("proposed", "==", "yes")
    spec["nodes"][0]["agent"] = "Proposer"
    assert [p.element for p in validate_workflow(WorkflowSpec.model_validate(spec), agents)] == ["edge:fast"]
    spec["edges"][-1]["condition"] = _cond("proposed", "==", True)
    assert validate_workflow(WorkflowSpec.model_validate(spec), agents) == []


def test_s6_ac2_operators_follow_the_field_type_table() -> None:
    from yuno.orchestrator.validation import OPERATORS_BY_TYPE

    for field, op, value in [("confidence", ">=", 0.5), ("confidence", "in", [0.1, 0.2]), ("summary", "in", ["a"]),
                             ("classification", "!=", "no_issue"), ("affected_merchants.length", "==", 0),
                             ("affected_merchants", "not_empty", None), ("evidence_ids", "is_empty", None)]:
        assert problems(_analyst_branch(field, op, value)) == [], (field, op)
    for field, op, value in [("affected_merchants", "==", ["M-1"]), ("summary", "<", 1), ("classification", ">", 1)]:
        assert elements(_analyst_branch(field, op, value)) == {"edge:fast"}, (field, op)
    assert OPERATORS_BY_TYPE["list"] == ["is_empty", "not_empty"]


def test_iss014_unlimited_loop_is_reported_on_the_back_edge_whatever_the_node_order() -> None:
    """ISS-014: with the Reviewer dropped first, the forward edge was blamed. Found by: S6 code review."""
    spec = _triage(edge_back={"max_traversals": None, "on_exhausted": None})
    spec["nodes"] = [spec["nodes"][1], spec["nodes"][0], *spec["nodes"][2:]]  # reviewer listed first
    assert [e for e, _ in problems(spec) if e.startswith("edge:")] == ["edge:back"]
    self_loop = _triage()
    self_loop["edges"].append({"id": "again", "source": "analyst", "target": "analyst",
                               "condition": _cond("confidence", "<", 0.2)})
    assert [e for e, _ in problems(self_loop) if e.startswith("edge:")] == ["edge:again"]


def test_iss013_evidence_ids_length_is_a_number_field() -> None:
    """ISS-013: `evidence_ids.length > 1` was refused as "needs a number field". Found by: S6 code review."""
    assert problems(_analyst_branch("evidence_ids.length", ">", 1)) == []
    assert problems(_analyst_branch("evidence_ids", "not_empty", None)) == []
    assert elements(_analyst_branch("evidence_ids", ">", 1)) == {"edge:fast"}
    assert elements(_analyst_branch("evidence_ids.length", ">", "two")) == {"edge:fast"}
