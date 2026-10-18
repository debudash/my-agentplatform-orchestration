"""S6: the Workflow builder. Bodies are exactly what the canvas sends; runs use the scripted model."""

from typing import Any

import httpx

from tests.conftest import create_agent, set_script, unique, wait_for_run
from yuno.domain.models import RunState
from yuno.orchestrator.prompts import step_input

# Findings and ReviewVerdict require evidence (S1 grounding), so each scripted Agent first runs a
# deterministic tool and cites its evidence ID through the scripted gateway's $evidence placeholder.
_EVIDENCE_CALL = {"tool": "compute_stats", "input": {"observed_declined": 3, "observed_total": 10, "baseline_rate": 0.05}}


def _submit(payload: dict[str, Any]) -> list[dict[str, Any]]:
    return [_EVIDENCE_CALL, {"tool": "submit_handoff", "input": {"payload": payload}}, {"text": "done"}]


async def _contract(api: httpx.AsyncClient, name: str) -> dict[str, Any]:
    r = await api.get("/contracts")
    assert r.status_code == 200, r.text
    return next(c for c in r.json()["contracts"] if c["name"] == name)


async def _agent(api: httpx.AsyncClient, prefix: str, contract: str = "Generic") -> str:
    name = unique(prefix)
    await create_agent(api, name=name, tools=["compute_stats"], output_contract=await _contract(api, contract))
    return name


def _node(node_id: str, x: float, y: float, agent: str | None = None, end: str | None = None) -> dict[str, Any]:
    node: dict[str, Any] = {"id": node_id, "kind": "end" if end else "agent", "label": node_id,
                            "position": {"x": x, "y": y}}
    if agent:
        node["agent"] = agent
    if end:
        node["end_status"] = end
    return node


def _cond(field: str, op: str, value: Any) -> dict[str, Any]:
    return {"mode": "all", "predicates": [{"field": field, "op": op, "value": value}]}


async def _events(api: httpx.AsyncClient, run_id: str, kind: str) -> list[dict[str, Any]]:
    return [e["data"] for e in (await api.get(f"/runs/{run_id}/events")).json() if e["type"] == kind]


async def _run(api: httpx.AsyncClient, workflow_id: str) -> dict[str, Any]:
    r = await api.post("/runs", json={"workflow_id": workflow_id, "input": {"question": "why?"}})
    assert r.status_code == 201, r.text
    return await wait_for_run(api, r.json()["id"], timeout=300)  # a loop is up to 6 Steps, each a fresh session


async def test_s6_ac1_canvas_workflow_saves_edits_and_runs_as_drawn(api: httpx.AsyncClient) -> None:
    first, second = await _agent(api, "s6-first"), await _agent(api, "s6-second")
    await set_script(f"agent:{first}", _submit({"result": "first"}))
    await set_script(f"agent:{second}", _submit({"result": "second"}))
    spec = {"name": unique("s6-canvas"), "description": "drawn", "start": "n1",
            "nodes": [_node("n1", 40, 80, agent=first), _node("n2", 320, 80, agent=second),
                      _node("end", 600, 80, end="completed")],
            "edges": [{"id": "e1", "source": "n1", "target": "n2", "order": 0, "is_default": True, "label": "next"},
                      {"id": "e2", "source": "n2", "target": "end", "order": 0, "is_default": True, "label": ""}],
            "limits": {"max_steps": 6, "max_wall_seconds": 300, "max_cost_usd": 0.2, "max_tokens": 100000}}
    r = await api.post("/workflows", json=spec)
    assert r.status_code == 201, r.text
    wf = r.json()
    assert wf["version"] == 1 and wf["spec"]["nodes"][1]["position"] == {"x": 320, "y": 80}
    assert wf["spec"]["limits"]["max_steps"] == 6

    run = await _run(api, wf["id"])
    assert run["status"] == "completed", run
    assert [s["node_id"] for s in run["steps"]] == ["n1", "n2"]

    # Edit on the canvas: n2 now starts, then hands to n1; nodes were dragged.
    spec["start"] = "n2"
    spec["nodes"][0]["position"] = {"x": 320, "y": 240}
    spec["edges"] = [{"id": "e1", "source": "n2", "target": "n1", "order": 0, "is_default": True, "label": ""},
                     {"id": "e2", "source": "n1", "target": "end", "order": 0, "is_default": True, "label": ""}]
    r = await api.put(f"/workflows/{wf['id']}", json=spec)
    assert r.status_code == 200, r.text
    assert r.json()["version"] == 2
    got = (await api.get(f"/workflows/{wf['id']}")).json()
    assert got["spec"]["nodes"][0]["position"] == {"x": 320, "y": 240} and got["spec"]["start"] == "n2"
    versions = (await api.get(f"/workflows/{wf['id']}/versions")).json()
    assert [v["version"] for v in versions] == [2, 1] and versions[1]["spec"]["start"] == "n1"

    run = await _run(api, wf["id"])
    assert run["status"] == "completed", run
    assert [s["node_id"] for s in run["steps"]] == ["n2", "n1"]
    assert [(e["from"], e["edge"], e["to"]) for e in await _events(api, run["id"], "routed")] == [
        ("n2", "e1", "n1"), ("n1", "e2", "end")]


def _findings(confidence: float) -> dict[str, Any]:
    return {"summary": "spike at PRV-A ($evidence[0])", "classification": "provider_issue", "confidence": confidence,
            "rationale": "$evidence[0]", "evidence_ids": ["$evidence[0]"]}


async def test_s6_ac2_condition_on_a_contract_field_routes_both_ways(api: httpx.AsyncClient) -> None:
    analyst, reviewer = await _agent(api, "s6-analyst", "Findings"), await _agent(api, "s6-reviewer")
    fields = {f["name"]: f["type"] for f in (await _contract(api, "Findings"))["fields"]}
    assert fields["confidence"] == "number"
    operators = (await api.get("/contracts")).json()["operators_by_type"]
    assert "<" in operators["number"] and "<" not in operators["text"] and operators["list"] == ["is_empty", "not_empty"]
    await set_script(f"agent:{reviewer}", _submit({"result": "looked again"}))
    spec = {"name": unique("s6-branch"), "start": "analyst",
            "nodes": [_node("analyst", 0, 0, agent=analyst), _node("reviewer", 300, -80, agent=reviewer),
                      _node("done", 600, 0, end="completed")],
            "edges": [{"id": "unsure", "source": "analyst", "target": "reviewer", "order": 0,
                       "condition": _cond("confidence", "<", 0.5), "label": "unsure"},
                      {"id": "else", "source": "analyst", "target": "done", "order": 1, "is_default": True},
                      {"id": "r2d", "source": "reviewer", "target": "done", "is_default": True}]}
    r = await api.post("/workflows", json=spec)
    assert r.status_code == 201, r.text
    wf_id = r.json()["id"]

    await set_script(f"agent:{analyst}", _submit(_findings(0.3)))
    low = await _run(api, wf_id)
    assert low["status"] == "completed", low
    assert [s["node_id"] for s in low["steps"]] == ["analyst", "reviewer"]
    assert (await _events(api, low["id"], "routed"))[0]["edge"] == "unsure"

    await set_script(f"agent:{analyst}", _submit(_findings(0.9)))
    high = await _run(api, wf_id)
    assert high["status"] == "completed", high
    assert [s["node_id"] for s in high["steps"]] == ["analyst"]
    assert (await _events(api, high["id"], "routed"))[0]["edge"] == "else"


async def test_s6_ac3_invalid_workflow_is_refused_with_problems_on_elements(api: httpx.AsyncClient) -> None:
    analyst, reviewer = await _agent(api, "s6-analyst", "Findings"), await _agent(api, "s6-reviewer", "ReviewVerdict")
    spec = {"name": unique("s6-broken"), "start": "analyst",
            "nodes": [_node("analyst", 0, 0, agent=analyst), _node("review", 300, 0, agent=reviewer),
                      _node("orphan", 300, 200, agent=reviewer), _node("done", 600, 0, end="completed")],
            "edges": [{"id": "a2r", "source": "analyst", "target": "review", "is_default": True},
                      {"id": "back", "source": "review", "target": "analyst",
                       "condition": _cond("verdict", "==", "reject")},
                      {"id": "bad", "source": "review", "target": "done", "condition": _cond("nope", "==", 1)},
                      {"id": "o2d", "source": "orphan", "target": "done", "is_default": True}]}
    r = await api.post("/workflows", json=spec)
    assert r.status_code == 422, r.text
    by_element: dict[str, list[str]] = {}
    for p in r.json()["problems"]:
        by_element.setdefault(p["element"], []).append(p["message"])
    assert "node:orphan" in by_element                                       # unreachable
    assert any("not in ReviewVerdict" in m for m in by_element["edge:bad"])  # unknown field
    assert any("max_traversals" in m for m in by_element["edge:back"])       # loop with no limit
    assert any("default" in m for m in by_element["node:review"])            # no always-takeable edge
    live = (await api.post("/workflows/validate", json=spec)).json()
    assert {p["element"] for p in live} == set(by_element)
    assert spec["name"] not in {w["name"] for w in (await api.get("/workflows")).json()}

    missing_start = {**spec, "start": "", "nodes": spec["nodes"][:2] + spec["nodes"][3:],
                     "edges": [{"id": "a2d", "source": "analyst", "target": "done", "is_default": True}]}
    r = await api.post("/workflows", json=missing_start)
    assert r.status_code == 422 and [p["element"] for p in r.json()["problems"]][0] == "workflow"


async def test_s6_ac4_rejection_loop_feeds_back_and_ends_at_on_exhausted(api: httpx.AsyncClient) -> None:
    analyst, reviewer = await _agent(api, "s6-analyst", "Findings"), await _agent(api, "s6-reviewer", "ReviewVerdict")
    feedback = "Cite the baseline for PRV-A (q-1)."
    await set_script(f"agent:{analyst}", _submit(_findings(0.8)))
    await set_script(f"agent:{reviewer}", _submit({"verdict": "reject", "feedback": feedback, "rationale": "$evidence[0]",
                                                          "evidence_ids": ["$evidence[0]"]}))
    spec = {"name": unique("s6-loop"), "start": "analyst",
            "nodes": [_node("analyst", 0, 0, agent=analyst), _node("review", 300, 0, agent=reviewer),
                      _node("done", 600, 0, end="completed"), _node("gave_up", 300, 200, end="failed")],
            "edges": [{"id": "a2r", "source": "analyst", "target": "review", "is_default": True},
                      {"id": "back", "source": "review", "target": "analyst", "order": 0, "label": "revise",
                       "condition": _cond("verdict", "==", "reject"), "max_traversals": 2, "on_exhausted": "gave_up"},
                      {"id": "ok", "source": "review", "target": "done", "order": 1, "is_default": True}]}
    r = await api.post("/workflows", json=spec)
    assert r.status_code == 201, r.text

    run = await _run(api, r.json()["id"])
    assert run["status"] == "failed" and run["status_reason"] == "end node gave_up", run
    assert [s["node_id"] for s in run["steps"]] == ["analyst", "review"] * 3
    state = RunState.model_validate(run["state"])
    assert state.review_feedback == [feedback] * 3 and state.loop_counts == {"back": 2}
    assert [h.node_id for h in state.handoffs] == ["analyst", "review"] * 3
    # What the Analyst is shown on a revision: the Reviewer's feedback, from the Run State.
    assert feedback in step_input(state, "analyst")
    assert await _events(api, run["id"], "loop_exhausted") == [
        {"edge": "back", "limit": 2, "on_exhausted": "gave_up"}]
    assert (await _events(api, run["id"], "routed"))[-1]["to"] == "gave_up"
