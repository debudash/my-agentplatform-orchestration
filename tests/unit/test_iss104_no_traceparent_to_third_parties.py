"""ISS-104: once tracing was set up, every httpx call carried our `traceparent`, including calls to Anthropic and
Telegram, and the SDK and auto-instrumentation ran even with no exporter configured.

Found by: S12 /code-review (spec: tracing must be a no-op without an exporter; never leak trace context outside).
"""

import os
import subprocess
import sys

import pytest

CHECK = """
import uuid
from opentelemetry import trace
from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor
from yuno.observability import tracing

tracing.setup_tracing("unit")
exporting = bool(tracing.get_settings().otel_exporter_otlp_endpoint)
assert not HTTPXClientInstrumentor().is_instrumented_by_opentelemetry, "httpx is globally instrumented"
sdk = type(trace.get_tracer_provider()).__name__ == "TracerProvider"
assert sdk == exporting, trace.get_tracer_provider()
run_id, step_id = uuid.uuid4(), uuid.uuid4()
trace_id = tracing.start_run_trace(run_id)
with tracing.step_span("step", trace_id, run_id, step_id):
    inside = tracing.headers_for("http://routing:8300/routes/changes")
    assert inside["traceparent"].split("-")[1] == trace_id, inside
    for outside in ("https://api.anthropic.com/v1/messages", "https://api.telegram.org/bot1:x/sendMessage"):
        assert "traceparent" not in tracing.headers_for(outside), outside
"""


@pytest.mark.parametrize("endpoint", ["", "http://127.0.0.1:9/"])
def test_iss104_trace_context_stays_inside_and_costs_nothing_without_an_exporter(endpoint: str) -> None:
    env = {**os.environ, "OTEL_EXPORTER_OTLP_ENDPOINT": endpoint}
    proc = subprocess.run([sys.executable, "-c", CHECK], capture_output=True, text=True, timeout=120, env=env)
    assert proc.returncode == 0, proc.stderr[-2000:]
