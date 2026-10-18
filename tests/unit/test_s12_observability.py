"""S12 units: JSON logs with correlation IDs and redaction in every service, and trace IDs that are OTel IDs."""

import json
import logging
import logging.config
import re
import uuid
from pathlib import Path

import pytest
from opentelemetry import trace
from opentelemetry.trace import NonRecordingSpan, SpanContext, TraceFlags

from yuno.observability import tracing
from yuno.observability.logging import register_secret, run_id_var, setup_logging, step_id_var, trace_id_var

BOT_TOKEN = "123456789:AAH-planted-bot-token-abcdefghijklmnop"
PLANTED = {
    "api key": "sk-ant-api03-PLANTEDsecretKEY0123456789",
    "bot url": f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage",
    "card": "4111 1111 1111 1111",
    "registered": "configured-webhook-secret-xyz",
    "header": "authorization: Bearer planted-bearer-value",
}
LEAKS = ["PLANTEDsecretKEY", "planted-bot-token", "4111 1111 1111 1111", "configured-webhook-secret-xyz",
         "planted-bearer-value"]
SERVICES = ["api", "worker", "gateway", "tools", "ingress"]
TRACE = re.compile(r"^[0-9a-f]{32}$")


def _lines(text: str) -> list[dict]:
    return [json.loads(line) for line in text.splitlines() if line.strip()]


def _plant(logger_names: list[str], planted: dict[str, str] = PLANTED) -> None:
    for name in logger_names:
        log = logging.getLogger(name)
        for label, secret in planted.items():
            log.warning("planted %s: %s", label, secret)
        try:
            raise RuntimeError(f"boom {PLANTED['api key']}")
        except RuntimeError:
            log.exception("failure with a secret in the traceback")


@pytest.mark.parametrize("service", SERVICES)
def test_s12_ac2_every_platform_service_logs_json_with_correlation_ids_and_redacts(service, capsys) -> None:
    setup_logging(service)
    register_secret(PLANTED["registered"])
    run, step, trace = str(uuid.uuid4()), str(uuid.uuid4()), "0af7651916cd43dd8448eb211c80319c"
    tokens = [run_id_var.set(run), step_id_var.set(step), trace_id_var.set(trace)]
    try:
        # uvicorn's own loggers too: they must reach the same redacting JSON handler.
        _plant(["yuno.test", "uvicorn.error", "uvicorn"])
    finally:
        for var, token in zip((run_id_var, step_id_var, trace_id_var), tokens, strict=True):
            var.reset(token)
    out = capsys.readouterr().out
    # Every line is JSON (parsed above); the planted ones are counted (a library may log too).
    lines = [line for line in _lines(out) if line["logger"] in ("yuno.test", "uvicorn.error", "uvicorn")]
    assert len(lines) == 3 * (len(PLANTED) + 1)
    for line in lines:
        assert line["service"] == service
        assert (line["run_id"], line["step_id"], line["trace_id"]) == (run, step, trace)
    for leak in LEAKS:
        assert leak not in out, leak


@pytest.mark.parametrize("service", ["routing", "provider_sandbox"])
def test_s12_ac2_stand_in_services_log_json_and_redact(service, capsys) -> None:
    # They never import yuno (so no registered secrets); their uvicorn is started with services/log_config.json.
    planted = {k: v for k, v in PLANTED.items() if k != "registered"}
    config = json.loads((Path(__file__).parents[2] / "services" / "log_config.json").read_text(encoding="utf-8"))
    logging.config.dictConfig(config)
    _plant(["uvicorn.error", "uvicorn.access", f"services.{service}"], planted)
    out = capsys.readouterr().out
    lines = _lines(out)
    assert len(lines) == 3 * (len(planted) + 1)
    assert all({"ts", "level", "logger", "msg", "trace_id"} <= set(line) for line in lines)
    for leak in LEAKS[:3] + LEAKS[4:]:
        assert leak not in out, leak


def _caller_span(trace_id: str) -> NonRecordingSpan:
    return NonRecordingSpan(SpanContext(int(trace_id, 16), 0x1234, is_remote=True, trace_flags=TraceFlags(1)))


def test_s12_ac2_log_lines_carry_the_active_span_trace_id(capsys) -> None:
    setup_logging("api")
    expected = "4bf92f3577b34da6a3ce929d0e0e4736"
    with trace.use_span(_caller_span(expected)):
        logging.getLogger("yuno.test").info("inside a request span")
    [line] = _lines(capsys.readouterr().out)
    assert line["trace_id"] == expected


def test_s12_ac1_run_trace_ids_are_valid_otel_ids_inherited_from_the_request_span() -> None:
    tracing.setup_tracing("unit")
    alone = tracing.start_run_trace(uuid.uuid4())
    assert TRACE.match(alone) and alone != "0" * 32
    caller = "4bf92f3577b34da6a3ce929d0e0e4736"
    with trace.use_span(_caller_span(caller)):
        assert tracing.start_run_trace(uuid.uuid4()) == caller


def test_s12_ac1_step_spans_share_the_run_trace_and_propagate_traceparent() -> None:
    tracing.setup_tracing("unit")
    run_id, step_id = uuid.uuid4(), uuid.uuid4()
    trace_id = tracing.start_run_trace(run_id)
    with tracing.step_span("step", trace_id, run_id, step_id) as span:
        ctx = span.get_span_context()
        assert format(ctx.trace_id, "032x") == trace_id
        assert ctx.span_id == tracing.span_id_for(step_id)
        assert trace_id_var.get() == trace_id
        carrier = tracing.headers_for("http://routing:8300/routes/changes")
        assert carrier["traceparent"].split("-")[1:3] == [trace_id, format(ctx.span_id, "016x")]
    # A service that resolves the Step later (gateway, tools, executor) joins the same trace.
    with tracing.child_of_step("model_call", trace_id, step_id):
        assert tracing.current_trace_id() == trace_id
    assert tracing.current_trace_id() is None
