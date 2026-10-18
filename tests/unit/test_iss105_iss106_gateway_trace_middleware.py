"""ISS-105: a malformed X-Yuno-Step (or X-Yuno-Run) header made /v1/messages answer 500.
ISS-106: the gateway's model-call span ended when the response headers were ready, before the body was sent.

Found by: S12 /code-review (gateway middleware).
"""

import os
import subprocess
import sys

from fastapi.testclient import TestClient


def test_iss105_malformed_attribution_header_is_a_400() -> None:
    from yuno.gateway.app import app

    with TestClient(app, raise_server_exceptions=False) as client:
        for header in ("x-yuno-step", "x-yuno-run"):
            r = client.post("/v1/messages", headers={header: "not-a-uuid"}, json={"model": "m", "messages": []})
            assert r.status_code == 400, (header, r.status_code, r.text)
            assert r.json()["type"] == "error"


PROBE = """
import uuid
from fastapi.responses import StreamingResponse
from fastapi.testclient import TestClient
from fastapi.routing import APIRoute
from opentelemetry import trace
import yuno.gateway.app as gw
from yuno.observability import tracing

RUN, STEP = uuid.uuid4(), uuid.uuid4()
tracing.setup_tracing("gateway", gw.app)

async def attribution(request):
    return gw.Attribution(run_id=RUN, step_id=STEP)
gw._attribution = attribution

class _Rows:
    def scalar_one_or_none(self):
        return "ab" * 16

class _Session:
    async def execute(self, *a, **k):
        return _Rows()
    async def __aenter__(self):
        return self
    async def __aexit__(self, *a):
        return False

gw.session_scope = lambda *a, **k: _Session()
seen = {}

async def streamed():
    async def body():
        yield b"first "
        seen["recording_at_last_chunk"] = trace.get_current_span().is_recording()
        yield b"last"
    return StreamingResponse(body(), media_type="text/event-stream")

gw.app.router.routes[:] = [r for r in gw.app.router.routes if not (isinstance(r, APIRoute) and r.path == "/v1/messages")]
gw.app.add_api_route("/v1/messages", streamed, methods=["POST"])
with TestClient(gw.app) as client:
    r = client.post("/v1/messages", json={})
    assert r.text == "first last", r.text
assert seen["recording_at_last_chunk"] is True, seen
"""


def test_iss106_model_call_span_covers_the_whole_streamed_body() -> None:
    env = {**os.environ, "OTEL_EXPORTER_OTLP_ENDPOINT": "http://127.0.0.1:9"}
    proc = subprocess.run([sys.executable, "-c", PROBE], capture_output=True, text=True, timeout=120, env=env)
    assert proc.returncode == 0, proc.stderr[-2000:]
