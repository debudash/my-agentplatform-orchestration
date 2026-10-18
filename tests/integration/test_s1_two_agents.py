"""S1: two Agents and a typed Handoff. Analyst → Reviewer on seeded data, with grounding enforced at submit."""

import re
from typing import Any

import httpx
from sqlalchemy import text

from tests.conftest import create_agent, set_script, unique, wait_for_run
from yuno.domain.models import BUILTIN_CONTRACTS

FINDINGS = BUILTIN_CONTRACTS["Findings"].model_dump(mode="json")
VERDICT = BUILTIN_CONTRACTS["ReviewVerdict"].model_dump(mode="json")

QUERY = {"tool": "query_declines", "input": {"window_minutes": 60, "group_by": "provider", "baseline_days": 7}}
STATS = {"tool": "compute_stats", "input": {"observed_declined": 80, "observed_total": 250, "baseline_rate": 0.05}}


def findings(**overrides: Any) -> dict[str, Any]:
    payload = {"summary": "PRV_B decline spike, see $evidence[0] and $evidence[-1]",
               "classification": "provider_issue", "affected_provider": "PRV_B", "confidence": 0.85,
               "rationale": "rate well above baseline ($evidence[0]), z-score significant ($evidence[-1])",
               "evidence_ids": "$evidence_all"}
    return {**payload, **overrides}


def submit(payload: dict[str, Any]) -> dict[str, Any]:
    return {"tool": "submit_handoff", "input": {"payload": payload}}


APPROVE = submit({"verdict": "approve", "feedback": "Numbers match $evidence[0].",
                  "rationale": "Re-checked the provider rates in $evidence[0].", "evidence_ids": ["$evidence[0]"]})
REJECT = submit({"verdict": "reject", "feedback": "Break the spike down by merchant before classifying.",
                 "rationale": "No merchant breakdown in the findings; see $evidence[0].",
                 "evidence_ids": ["$evidence[0]"]})


async def triage_workflow(api: httpx.AsyncClient, analyst_turns: list, reviewer_turns: list,
                          max_traversals: int = 2) -> tuple[dict, str, str]:
    """Test-local Analyst and Reviewer (unique names) wired like the seeded decline-triage Workflow."""
    analyst, reviewer = unique("s1-analyst"), unique("s1-reviewer")
    await create_agent(api, name=analyst, tools=["query_declines", "compute_stats"], output_contract=FINDINGS)
    await create_agent(api, name=reviewer, tools=["query_declines", "compute_stats"], output_contract=VERDICT)
    await set_script(f"agent:{analyst}", analyst_turns)
    await set_script(f"agent:{reviewer}", reviewer_turns)
    spec = {"name": unique("s1-triage"), "start": "analyst", "nodes": [
        {"id": "analyst", "kind": "agent", "agent": analyst},
        {"id": "review", "kind": "agent", "agent": reviewer},
        {"id": "done", "kind": "end", "end_status": "completed"},
        {"id": "failed", "kind": "end", "end_status": "failed"}], "edges": [
        {"id": "to_review", "source": "analyst", "target": "review", "is_default": True},
        {"id": "send_back", "source": "review", "target": "analyst", "label": "send back with feedback",
         "max_traversals": max_traversals, "on_exhausted": "failed",
         "condition": {"predicates": [{"field": "verdict", "op": "==", "value": "reject"}]}},
        {"id": "approved", "source": "review", "target": "done", "is_default": True}]}
    r = await api.post("/workflows", json=spec)
    assert r.status_code == 201, r.text
    return r.json(), analyst, reviewer


async def start(api: httpx.AsyncClient, timeout: float = 90.0, **body: Any) -> dict[str, Any]:
    r = await api.post("/runs", json=body)
    assert r.status_code == 201, r.text
    return await wait_for_run(api, r.json()["id"], timeout=timeout)


async def events(api: httpx.AsyncClient, run_id: str, type_: str | None = None) -> list[dict[str, Any]]:
    rows = (await api.get(f"/runs/{run_id}/events")).json()
    return [e for e in rows if type_ is None or e["type"] == type_]


def run_evidence(run: dict[str, Any]) -> set[str]:
    return {c["evidence_id"] for c in run["tool_calls"] if c["ok"] and c["evidence_id"]}


HAPPY_ANALYST = [QUERY, STATS, submit(findings()), {"text": "done"}]
HAPPY_REVIEWER = [QUERY, APPROVE, {"text": "done"}]


async def test_s1_ac1_analyst_then_reviewer_on_seeded_data(api: httpx.AsyncClient) -> None:
    wf, analyst, reviewer = await triage_workflow(api, HAPPY_ANALYST, HAPPY_REVIEWER)
    run = await start(api, workflow_id=wf["id"], input={"question": "Any decline spike?"})

    assert run["status"] == "completed", run
    assert [(s["node_id"], s["status"]) for s in run["steps"]] == [("analyst", "submitted"), ("review", "submitted")]
    query = next(c for c in run["tool_calls"] if c["tool"] == "query_declines")
    assert query["ok"] and query["result"]["data"]["rows"], "query_declines must see the seeded transactions"
    assert any(c["tool"] == "compute_stats" and c["ok"] for c in run["tool_calls"])
    handoffs = run["state"]["handoffs"]
    assert [(h["agent"], h["contract"]) for h in handoffs] == [(analyst, "Findings"), (reviewer, "ReviewVerdict")]
    assert handoffs[0]["payload"]["classification"] == "provider_issue"
    assert handoffs[1]["payload"]["verdict"] == "approve"


async def test_s1_ac1_seeded_decline_triage_workflow_is_valid(api: httpx.AsyncClient) -> None:
    seeded = next(w for w in (await api.get("/workflows")).json() if w["template"] == "decline-triage")
    nodes = {n["id"]: n for n in seeded["spec"]["nodes"]}
    assert nodes["analyst"]["agent"] == "Analyst" and nodes["review"]["agent"] == "Reviewer"
    loop = next(e for e in seeded["spec"]["edges"] if e["source"] == "review" and e["target"] == "analyst")
    assert loop["max_traversals"] == 2 and nodes[loop["on_exhausted"]]["end_status"] == "failed"
    assert (await api.post("/workflows/validate", json=seeded["spec"])).json() == []


async def test_s1_ac2_invalid_handoff_is_returned_then_accepted(api: httpx.AsyncClient) -> None:
    analyst_turns = [QUERY, STATS, submit(findings(classification="maybe")), submit(findings()), {"text": "done"}]
    wf, _, _ = await triage_workflow(api, analyst_turns, HAPPY_REVIEWER)
    run = await start(api, workflow_id=wf["id"])

    assert run["status"] == "completed", run
    assert run["steps"][0]["status"] == "submitted"
    submits = [c for c in run["tool_calls"] if c["tool"] == "submit_handoff" and c["step_id"] == run["steps"][0]["id"]]
    assert [c["ok"] for c in submits] == [False, True]
    assert submits[0]["error_code"] == "INVALID_ARGS" and "classification" in submits[0]["result"]["error"]["message"]
    rejected = await events(api, run["id"], "handoff_rejected")
    assert len(rejected) == 1 and rejected[0]["data"]["problems"][0]["field"] == "classification"
    assert run["handoffs"][0]["payload"]["classification"] == "provider_issue"


async def test_s1_ac2_step_fails_after_handoff_retry_limit(api: httpx.AsyncClient) -> None:
    name = unique("s1-sloppy")
    agent = await create_agent(api, name=name, tools=["query_declines"], output_contract=FINDINGS,
                               limits={"handoff_retries": 2})
    bad = submit(findings(classification="maybe"))
    # Three rejected submissions use up the two retries; the valid fourth one must be refused.
    await set_script(f"agent:{name}", [QUERY, bad, bad, bad, submit(findings()), {"text": "done"}])
    run = await start(api, agent_id=agent["id"])

    assert run["status"] == "failed" and run["status_reason"] == "no valid handoff", run
    assert run["steps"][0]["status"] == "failed"
    assert run["handoffs"] == []
    assert len(await events(api, run["id"], "handoff_rejected")) == 3
    assert len(await events(api, run["id"], "handoff_retries_exhausted")) == 1


async def test_s1_ac3_handoff_citing_unknown_evidence_is_rejected(api: httpx.AsyncClient) -> None:
    made_up = findings(evidence_ids=["q-deadbeef", "$evidence[0]"])
    wf, _, _ = await triage_workflow(api, [QUERY, STATS, submit(made_up), submit(findings()), {"text": "done"}],
                                     HAPPY_REVIEWER)
    run = await start(api, workflow_id=wf["id"])

    assert run["status"] == "completed", run
    rejected = await events(api, run["id"], "handoff_rejected")
    assert len(rejected) == 1 and "q-deadbeef" in str(rejected[0]["data"]["problems"])
    for call in run["tool_calls"]:
        if call["tool"] in ("query_declines", "compute_stats"):
            assert call["ok"] and call["evidence_id"] == call["result"]["evidence_id"]
            assert call["evidence_id"][:2] in ("q-", "c-")
    evidence = run_evidence(run)
    assert all(h["payload"]["evidence_ids"] for h in run["handoffs"])
    for h in run["handoffs"]:
        assert set(h["payload"]["evidence_ids"]) <= evidence, (h, evidence)


async def test_s1_ac3_missing_evidence_and_unknown_ids_in_text_are_rejected(api: httpx.AsyncClient) -> None:
    analyst_turns = [QUERY, STATS, submit(findings(evidence_ids=[])),
                     submit(findings(rationale="Spike confirmed by q-0badf00d and $evidence[0].")),
                     submit(findings()), {"text": "done"}]
    wf, _, _ = await triage_workflow(api, analyst_turns, HAPPY_REVIEWER)
    run = await start(api, workflow_id=wf["id"])

    assert run["status"] == "completed", run
    first, second = [e["data"]["problems"] for e in await events(api, run["id"], "handoff_rejected")]
    assert first == [{"field": "evidence_ids", "problem": "this contract requires at least one evidence ID"}]
    assert [p["field"] for p in second] == ["text"] and "q-0badf00d" in second[0]["problem"]
    for h in run["handoffs"]:
        text_ids = re.findall(r"[qcp]-[0-9a-f]{8}", f"{h['payload'].get('summary', '')} {h['payload']['rationale']}")
        assert set(text_ids) <= run_evidence(run)


async def test_s1_ac3_evidence_from_another_run_is_rejected(api: httpx.AsyncClient) -> None:
    probe = unique("s1-probe")
    agent = await create_agent(api, name=probe, tools=["compute_stats"])
    unusual = {"tool": "compute_stats", "input": {"observed_declined": 17, "observed_total": 101, "baseline_rate": 0.0371}}
    await set_script(f"agent:{probe}", [unusual, submit({"result": "ok", "evidence_ids": ["$evidence[0]"]}),
                                        {"text": "done"}])
    first = await start(api, agent_id=agent["id"])
    foreign = first["tool_calls"][0]["evidence_id"]

    thief = unique("s1-thief")
    agent2 = await create_agent(api, name=thief, tools=["compute_stats"])
    await set_script(f"agent:{thief}", [submit({"result": "ok", "evidence_ids": [foreign]}), {"text": "done"}])
    second = await start(api, agent_id=agent2["id"])
    rejected = await events(api, second["id"], "handoff_rejected")
    assert rejected and foreign in str(rejected[0]["data"]["problems"])
    assert second["handoffs"] == []


async def test_s1_ac4_tokens_and_cost_per_step_and_run(api: httpx.AsyncClient) -> None:
    wf, _, _ = await triage_workflow(api, HAPPY_ANALYST, HAPPY_REVIEWER)
    run = await start(api, workflow_id=wf["id"])

    assert run["status"] == "completed", run
    for step in run["steps"]:
        assert step["tokens_in"] > 0 and step["tokens_out"] > 0 and step["cost_usd"] > 0, step
    assert run["tokens_in"] == sum(s["tokens_in"] for s in run["steps"])
    assert run["tokens_out"] == sum(s["tokens_out"] for s in run["steps"])
    assert abs(run["cost_usd"] - sum(s["cost_usd"] for s in run["steps"])) < 1e-5
    finished = (await events(api, run["id"], "run_finished"))[0]["data"]
    assert finished["cost_usd"] > 0 and finished["tokens_in"] == run["tokens_in"]


async def test_s1_ac5_gateway_rejects_thinking_summaries() -> None:
    body = {"model": "claude-haiku-5-5", "max_tokens": 64, "thinking": {"type": "adaptive", "display": "summarized"},
            "messages": [{"role": "user", "content": "hi"}]}
    async with httpx.AsyncClient(timeout=10) as c:
        r = await c.post("http://gateway:8200/v1/messages", json=body)
    assert r.status_code == 400 and "thinking" in r.text


async def test_s1_ac5_narration_is_never_stored(api: httpx.AsyncClient, db) -> None:  # noqa: ANN001
    marker = f"NARRATION-{unique('m')}"
    analyst_turns = [{"text": f"{marker} Let me look at the declines first.", "tools": [QUERY]},
                     {"text": f"{marker} Now the statistics.", "tools": [STATS]},
                     submit(findings()), {"text": f"{marker} All done."}]
    wf, _, _ = await triage_workflow(api, analyst_turns, HAPPY_REVIEWER)
    run = await start(api, workflow_id=wf["id"])
    assert run["status"] == "completed", run

    like = {"m": f"%{marker}%"}
    checks = {
        "events": "SELECT count(*) FROM events WHERE data::text LIKE :m",
        "tool_calls": "SELECT count(*) FROM tool_calls WHERE args::text LIKE :m OR result::text LIKE :m",
        "handoffs": "SELECT count(*) FROM handoffs WHERE payload::text LIKE :m",
        "runs": "SELECT count(*) FROM runs WHERE state::text LIKE :m",
        "steps": "SELECT count(*) FROM steps WHERE coalesce(status_reason, '') LIKE :m",
        "model_calls": "SELECT count(*) FROM model_calls WHERE coalesce(error, '') LIKE :m",
    }
    found = {table: (await db.execute(text(sql), like)).scalar() for table, sql in checks.items()}
    assert all(n == 0 for n in found.values()), found


async def test_s1_review_rejection_loops_back_with_feedback(api: httpx.AsyncClient) -> None:
    wf, _, _ = await triage_workflow(api, HAPPY_ANALYST, [QUERY, REJECT, {"text": "done"}], max_traversals=2)
    run = await start(api, timeout=240.0, workflow_id=wf["id"])  # six Steps

    assert run["status"] == "failed" and run["status_reason"] == "end node failed", run
    assert [s["node_id"] for s in run["steps"]] == ["analyst", "review"] * 3
    state = run["state"]
    assert len(state["review_feedback"]) == 3 and "merchant" in state["review_feedback"][0]
    assert state["loop_counts"] == {"send_back": 2}
    loops = [e["data"] for e in await events(api, run["id"], "routed") if e["data"]["edge"] == "send_back"]
    assert [(d["to"], d["loop"], d["max"]) for d in loops] == [("analyst", 1, 2), ("analyst", 2, 2), ("failed", 2, 2)]
    assert loops[0]["condition"] == {"mode": "all", "predicates": [{"field": "verdict", "op": "==", "value": "reject"}]}
    exhausted = await events(api, run["id"], "loop_exhausted")
    assert exhausted and exhausted[0]["data"]["on_exhausted"] == "failed"


async def test_s1_get_provider_status_wraps_incident_notes(api: httpx.AsyncClient) -> None:
    name = unique("s1-status")
    agent = await create_agent(api, name=name, tools=["get_provider_status"])
    await set_script(f"agent:{name}", [{"tool": "get_provider_status", "input": {"provider": "PRV_B"}},
                                       submit({"result": "PRV_B degraded", "evidence_ids": ["$evidence[0]"]}),
                                       {"text": "done"}])
    run = await start(api, agent_id=agent["id"])

    assert run["status"] == "completed", run
    call = next(c for c in run["tool_calls"] if c["tool"] == "get_provider_status")
    assert call["ok"] and call["evidence_id"].startswith("p-")
    assert call["result"]["data"]["status"] == "degraded"
    assert call["injection_suspected"] is True
    notes = call["result"]["untrusted_text"]
    assert notes and all(n["text"].startswith("<<untrusted:provider:PRV_B:incident") for n in notes)
    assert set(call["result"]["data"]["incidents"][0]) == {"index", "started_at"}, "titles and notes are untrusted"
    assert {n["source"].rsplit(":", 1)[1] for n in notes} == {"title", "note"}

