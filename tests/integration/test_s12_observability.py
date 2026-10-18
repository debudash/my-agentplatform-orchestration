"""S12: one trace ID across services, metrics/health/readiness, the ops summary, and the status-endpoint bench."""

import os
import re
import secrets
import subprocess
import sys
from pathlib import Path

import httpx
import pytest
from opentelemetry import trace
from opentelemetry.trace import NonRecordingSpan, SpanContext, TraceFlags

from tests.conftest import create_agent, set_script, unique, wait_for_run
from tests.integration.approvals import actions, change, decide, routing_changes, start, wait_action

GATEWAY = "http://gateway:8200"
SAMPLE = re.compile(r"^([a-zA-Z_:][a-zA-Z0-9_:]*)(\{[^}]*\})? (-?[0-9.eE+-]+|NaN|\+Inf|-Inf)$")


def _metric_names(text: str) -> set[str]:
    """Parse Prometheus text exposition strictly enough to catch a malformed line."""
    names = set()
    for line in text.splitlines():
        if not line or line.startswith("#"):
            continue
        m = SAMPLE.match(line)
        assert m, f"not a Prometheus sample: {line!r}"
        names.add(m.group(1))
    return names


async def test_s12_ac1_one_trace_id_follows_a_run_across_services(api: httpx.AsyncClient) -> None:
    # The API joins the caller's trace: the Run's trace ID is the one in the request's traceparent.
    trace_id, span_id = secrets.token_hex(16), secrets.token_hex(8)
    headers = {"X-User": "ana", "traceparent": f"00-{trace_id}-{span_id}-01"}
    # The same context is current too, so the header holds even if this process's httpx is instrumented.
    caller = SpanContext(int(trace_id, 16), int(span_id, 16), is_remote=True, trace_flags=TraceFlags(1))
    with trace.use_span(NonRecordingSpan(caller)):
        run = await start(api, [change(merchant="M-08", pct=5)], headers=headers, wait_for={"awaiting_approval"})
    assert run["trace_id"] == trace_id

    events = (await api.get(f"/runs/{run['id']}/events")).json()
    by_type: dict[str, list[dict]] = {}
    for e in events:
        by_type.setdefault(e["type"], []).append(e["data"])
    # Worker (Step span), gateway (each model call) and tools (each tool call) all ran inside the Run's trace.
    assert by_type["step_started"] and all(d["trace_id"] == trace_id for d in by_type["step_started"])
    assert by_type["model_call"] and all(d["trace_id"] == trace_id for d in by_type["model_call"])
    assert by_type["tool_call"] and all(d["trace_id"] == trace_id for d in by_type["tool_call"])

    # Routing (an external stand-in that never imports yuno) received the executor's call with the same trace.
    [action] = await actions(api, run["id"])
    assert (await decide(api, action["id"], "approve")).status_code == 200
    await wait_action(api, action["id"], {"executed"})
    [routed] = await routing_changes(action["idempotency_key"])
    version, received_trace, span_id, _ = routed["traceparent"].split("-")
    assert (version, received_trace) == ("00", trace_id) and span_id != "0" * 16
    await wait_for_run(api, run["id"])


async def test_s12_ac1_runs_started_without_a_caller_trace_get_a_valid_trace_id(api: httpx.AsyncClient) -> None:
    name = unique("s12-plain")
    agent = await create_agent(api, name=name, tools=[])
    await set_script(f"agent:{name}", [{"tool": "submit_handoff", "input": {"payload": {"result": "ok"}}},
                                       {"text": "done"}])
    r = await api.post("/runs", json={"agent_id": agent["id"]})
    run = await wait_for_run(api, r.json()["id"])
    assert re.fullmatch(r"[0-9a-f]{32}", run["trace_id"]) and run["trace_id"] != "0" * 32
    events = (await api.get(f"/runs/{run['id']}/events")).json()
    assert {e["data"]["trace_id"] for e in events if e["type"] == "model_call"} == {run["trace_id"]}


async def test_s12_ac3_metrics_health_and_readiness(api: httpx.AsyncClient) -> None:
    assert (await api.get("/healthz")).json()["status"] == "ok"
    ready = (await api.get("/readyz")).json()
    assert ready["status"] == "ready" and ready["checks"] == {"database": "ok", "gateway": "ok"}
    r = await api.get("/metrics")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/plain")
    names = _metric_names(r.text)
    for metric in ("yuno_runs_total", "yuno_runs_active", "yuno_step_duration_seconds_bucket",
                   "yuno_tool_calls_total", "yuno_approvals_pending", "yuno_queue_depth", "yuno_model_calls_total",
                   "yuno_tokens_total", "yuno_cost_usd_total", "yuno_memories_pending"):
        assert metric in names, metric

    async with httpx.AsyncClient(base_url=GATEWAY, timeout=10) as gw:
        assert (await gw.get("/healthz")).status_code == 200
        assert (await gw.get("/readyz")).json()["checks"] == {"database": "ok"}
        g = await gw.get("/metrics")
    assert g.status_code == 200
    names = _metric_names(g.text)
    # Model calls, tokens and cost come from the API only (one source); the gateway has what the DB doesn't.
    for metric in ("yuno_gateway_model_call_seconds_bucket", "yuno_gateway_budget_refusals_total",
                   "yuno_gateway_cassette_misses_total"):
        assert metric in names, metric


async def test_s12_ac3_ops_summary_shows_queue_approvals_spend_and_mode(api: httpx.AsyncClient) -> None:
    run = await start(api, [change(merchant="M-08", pct=1)], wait_for={"awaiting_approval"})
    ops = (await api.get("/ops/summary")).json()
    assert ops["model_mode"] == "scripted"
    assert ops["pending_approvals"] >= 1 and ops["runs_awaiting_approval"] >= 1
    assert isinstance(ops["queue_depth"], int) and isinstance(ops["runs_running"], int)
    assert ops["spend_today_usd"] >= 0 and ops["daily_budget_usd"] > 0
    assert "pending_memories" in ops and "next_schedules" in ops and "recent_terminations" in ops
    assert set(ops["telegram"]) >= {"configured", "webhook_registered"}
    assert "jaeger_url" in ops
    [action] = await actions(api, run["id"])
    assert (await decide(api, action["id"], "reject", "s12 cleanup")).status_code == 200


@pytest.mark.bench
@pytest.mark.skipif(os.environ.get("YUNO_BENCH") != "1", reason="load test: set YUNO_BENCH=1, or run make bench")
def test_s12_ac4_bench_status_endpoints_p95_below_500ms(tmp_path: Path) -> None:
    report = tmp_path / "bench.md"
    env = {**os.environ, "PYTHONPATH": str(Path(__file__).parents[2])}
    proc = subprocess.run([sys.executable, "-m", "evals.bench", "--base", os.environ.get("YUNO_TEST_API",
                           "http://api:8000"), "--duration", "10", "--report", str(report)],
                          capture_output=True, text=True, timeout=180, env=env, cwd=Path(__file__).parents[2])
    assert proc.returncode == 0, proc.stdout + proc.stderr
    text = report.read_text(encoding="utf-8")
    for endpoint in ("/runs", "/runs/{id}", "/runs/{id}/events", "/ops/summary", "/readyz"):
        assert f"| {endpoint} |" in text, text
    assert "PASS" in text
