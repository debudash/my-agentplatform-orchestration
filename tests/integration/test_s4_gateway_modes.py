"""S4: gateway live and replay modes, against a stand-in for Anthropic (services/anthropic_stub).

gateway-live holds a fake key and records into a scratch Cassette directory; gateway-replay has no key, so
it starts in replay mode, and reads the same directory. The main test gateway stays scripted.
"""

import json
import os
from pathlib import Path
from typing import Any

import httpx

from tests.conftest import create_agent, set_script, unique, wait_for_run
from yuno.gateway.cassettes import cassette_key
from yuno.gateway.spend import SpendLedger
from yuno.observability.logging import redact

STUB = os.environ.get("YUNO_TEST_ANTHROPIC_STUB", "http://anthropic-stub:8700")
LIVE = os.environ.get("YUNO_TEST_GATEWAY_LIVE", "http://gateway-live:8200")
REPLAY = os.environ.get("YUNO_TEST_GATEWAY_REPLAY", "http://gateway-replay:8200")
CASSETTES = Path(os.environ.get("YUNO_TEST_LIVE_CASSETTES", "/workspace/live-cassettes"))
SPEND = Path(os.environ.get("YUNO_TEST_LIVE_SPEND", "/workspace/live-spend"))
FAKE_KEY = os.environ.get("YUNO_TEST_FAKE_KEY", "sk-ant-test-0000000000")
CLIENT_KEY = "sk-ant-client-side-dummy-0000"  # what OpenCode sends the gateway; must never go upstream
RECORD_FIELDS = {"key", "model", "requested_model", "streamed", "fell_back", "recorded_at", "response", "message"}


def _body(stream: bool, marker: str | None = None) -> dict[str, Any]:
    return {"model": "claude-haiku-5-5", "max_tokens": 512, "stream": stream,
            "system": [{"type": "text", "text": "You are a test agent.", "cache_control": {"type": "ephemeral"}}],
            "metadata": {"user_id": "ses_abc123"},
            "tools": [{"name": "yuno_query_declines", "description": "declines",
                       "input_schema": {"type": "object", "properties": {}}}],
            "messages": [{"role": "user", "content": f"check declines {marker or unique('s4')}"}]}


async def _post(base: str, body: dict[str, Any], **headers: str) -> httpx.Response:
    hdrs = {"x-api-key": CLIENT_KEY, "anthropic-version": "2023-06-01", "authorization": f"Bearer {CLIENT_KEY}"}
    async with httpx.AsyncClient(base_url=base, timeout=30) as c:
        return await c.post("/v1/messages", json=body, headers={**hdrs, **headers})


def _cassette(key: str) -> Path:
    return CASSETTES / key[:2] / f"{key}.json"


async def test_s4_ac1_live_records_bodies_only_and_replay_is_byte_identical() -> None:
    async with httpx.AsyncClient(base_url=STUB, timeout=10) as c:
        await c.delete("/_received")
    for stream in (True, False):
        body = _body(stream)
        key = cassette_key(body)
        live = await _post(LIVE, body)
        assert live.status_code == 200, live.text
        assert live.headers["content-type"].startswith("text/event-stream" if stream else "application/json")

        # Upstream got the gateway's own key, never the client's.
        async with httpx.AsyncClient(base_url=STUB, timeout=10) as c:
            upstream = (await c.get("/_received")).json()[-1]
        assert upstream["headers"]["x-api-key"] == FAKE_KEY
        assert CLIENT_KEY not in json.dumps(upstream["headers"])

        # The Cassette holds bodies only: no headers, no key, nothing secret-shaped.
        path = _cassette(key)
        assert path.exists(), f"no Cassette written at {path}"
        raw = path.read_text(encoding="utf-8")
        record = json.loads(raw)
        assert set(record) <= RECORD_FIELDS, set(record) - RECORD_FIELDS
        assert record["key"] == key and record["streamed"] is stream
        for needle in (FAKE_KEY, CLIENT_KEY, "x-api-key", "authorization", "anthropic-version", "ses_abc123"):
            assert needle not in raw, f"Cassette contains {needle!r}"
        assert redact(raw) == raw

        # Replay, with different client headers, returns exactly the recorded bytes.
        replay = await _post(REPLAY, body, **{"x-api-key": "other", "anthropic-beta": "x"})
        assert replay.status_code == 200, replay.text
        assert replay.content == live.content
        assert replay.content.decode() == record["response"]


async def test_s4_ac2_replay_miss_is_a_loud_400_naming_the_request(api: httpx.AsyncClient) -> None:
    # ISS-071: a miss is a final 400 with a typed `yuno_error` (a 409 was retried by the runtime for 70-100 s).
    body = _body(True)
    key = cassette_key(body)
    r = await _post(REPLAY, body)
    assert r.status_code == 400, r.text
    error = r.json()["error"]
    assert (error["type"], error["yuno_error"]) == ("invalid_request_error", "cassette_miss")
    assert error["message"].startswith("cassette_miss:")
    assert key in error["message"] and "claude-haiku-5-5" in error["message"]
    assert "make eval-record" in error["message"]

    # Attributed to a Run, the miss is also an event on that Run.
    name = unique("s4-miss")
    agent = await create_agent(api, name=name, tools=[])
    await set_script(f"agent:{name}", [{"tool": "submit_handoff", "input": {"payload": {"result": "ok"}}},
                                       {"text": "done"}])
    run = await wait_for_run(api, (await api.post("/runs", json={"agent_id": agent["id"]})).json()["id"])
    r = await _post(REPLAY, _body(False), **{"x-yuno-run": run["id"]})
    assert r.status_code == 400
    misses = [e for e in (await api.get(f"/runs/{run['id']}/events")).json() if e["type"] == "cassette_miss"]
    assert misses and misses[0]["data"]["model"] == "claude-haiku-5-5"
    assert misses[0]["data"]["key"] in r.json()["error"]["message"]


async def test_s4_ac5_gateway_without_a_key_reports_replay_mode() -> None:
    async with httpx.AsyncClient(timeout=10) as c:
        assert (await c.get(f"{REPLAY}/healthz")).json()["mode"] == "replay"
        assert (await c.get(f"{LIVE}/healthz")).json()["mode"] == "live"
        # The main test gateway is set to scripted explicitly, and an explicit mode wins.
        assert (await c.get("http://gateway:8200/healthz")).json()["mode"] == "scripted"


async def test_s4_live_daily_budget_counts_spend_kept_outside_the_database() -> None:
    """The daily budget survives `down -v`: today's live spend is also kept in a ledger file."""
    ledger = SpendLedger(SPEND)
    before = ledger.spent()
    r = await _post(LIVE, _body(False))
    assert r.status_code == 200, r.text
    assert ledger.spent() > before, "a live call adds its cost to the ledger"

    path = SPEND / f"spend-{ledger.today()}.json"
    saved = path.read_text(encoding="utf-8")
    try:
        path.write_text(json.dumps({"day": ledger.today(), "usd": 1_000_000.0}), encoding="utf-8")
        refused = await _post(LIVE, _body(False))
        assert refused.status_code == 400
        assert "daily budget" in refused.json()["error"]["message"]
    finally:
        path.write_text(saved, encoding="utf-8")
