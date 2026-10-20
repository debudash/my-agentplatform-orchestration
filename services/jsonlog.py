"""JSON log lines for the stand-in services, which never import yuno: the same shape and redaction rules, kept small.

uvicorn loads it through `--log-config services/log_config.json`; the service name comes from SERVICE_NAME.
`trace_id` comes from the incoming `traceparent` header (kept per request by `TraceparentMiddleware`), so a line
can be joined to a Run's trace.

Redaction uses the platform's pattern list, kept identical (tests/unit/test_s12_redaction_parity.py). The stand-ins
hold no configured secrets, so they register none: only the patterns apply here.
"""

import contextvars
import json
import logging
import os
import re
from datetime import UTC, datetime

trace_id_var: contextvars.ContextVar[str | None] = contextvars.ContextVar("trace_id", default=None)
traceparent_var: contextvars.ContextVar[str | None] = contextvars.ContextVar("traceparent", default=None)
run_id_var: contextvars.ContextVar[str | None] = contextvars.ContextVar("run_id", default=None)
step_id_var: contextvars.ContextVar[str | None] = contextvars.ContextVar("step_id", default=None)
TRACEPARENT = re.compile(r"^00-([0-9a-f]{32})-([0-9a-f]{16})-[0-9a-f]{2}$")
UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")

# A card number is 13-19 digits on word boundaries, unless the run starts or ends inside a full UUID (ISS-138).
_HEX, _G4 = "[0-9A-Fa-f]", "[0-9A-Fa-f]{4}"
_PAN = (r"\b(?!"
        rf"(?={_HEX}{{8}}-{_G4}-{_G4}-{_G4}-{_HEX}{{12}}\b)"
        rf"|(?<={_HEX}{{8}}-)(?={_G4}-{_G4}-{_G4}-{_HEX}{{12}}\b)"
        rf"|(?<={_HEX}{{8}}-{_G4}-)(?={_G4}-{_G4}-{_HEX}{{12}}\b)"
        rf"|(?<={_HEX}{{8}}-{_G4}-{_G4}-)(?={_G4}-{_HEX}{{12}}\b)"
        rf"|(?<={_HEX}{{8}}-{_G4}-{_G4}-{_G4}-)(?={_HEX}{{12}}\b)"
        r")(?:\d[ -]?){12,18}\d\b"
        rf"(?!-{_G4}-{_G4}-{_G4}-{_HEX}{{12}}\b|-{_G4}-{_G4}-{_HEX}{{12}}\b|-{_G4}-{_HEX}{{12}}\b|-{_HEX}{{12}}\b)")

_SECRET_PATTERNS = [
    (re.compile(r"sk-ant-[A-Za-z0-9_\-]{8,}"), "sk-ant-***"),
    (re.compile(r"/bot\d{5,}:[A-Za-z0-9_\-]{20,}"), "/bot***"),
    (re.compile(r"\b\d{5,}:[A-Za-z0-9_\-]{30,}\b"), "***telegram-token***"),
    # The credential after an optional scheme is masked (ISS-100 on the platform side).
    (re.compile(r"(?i)(x-api-key|authorization|x-telegram-bot-api-secret-token)(\"?\s*[:=]\s*\"?)"
                r"(?:(?:bearer|basic|token|bot)\s+)?[^\s\",}]+"), r"\1\2***"),
    # Card numbers stand alone, never inside a UUID (ISS-134 on the platform side).
    (re.compile(_PAN), "***pan***"),
]


def redact(text: str) -> str:
    for pattern, repl in _SECRET_PATTERNS:
        text = pattern.sub(repl, text)
    return text


class JsonFormatter(logging.Formatter):
    def __init__(self, service: str | None = None) -> None:
        super().__init__()
        self.service = service or os.environ.get("SERVICE_NAME", "stand-in")

    def format(self, record: logging.LogRecord) -> str:
        entry = {"ts": datetime.now(UTC).isoformat(), "level": record.levelname.lower(), "service": self.service,
                 "logger": record.name, "msg": record.getMessage(), "run_id": run_id_var.get(), "step_id": step_id_var.get(),
                 "trace_id": trace_id_var.get(),
                 **getattr(record, "fields", {})}
        if record.exc_info:
            entry["exc"] = self.formatException(record.exc_info)
        return redact(json.dumps(entry, default=str))


class TraceparentMiddleware:
    """ASGI middleware: keep the caller's W3C trace context and X-Yuno-Run/X-Yuno-Step for this request's log lines
    and records (only well-formed values are kept)."""

    def __init__(self, app) -> None:  # noqa: ANN001
        self.app = app

    async def __call__(self, scope, receive, send) -> None:  # noqa: ANN001
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = dict(scope.get("headers") or [])

        def value(name: bytes) -> str:
            return headers.get(name, b"").decode("latin-1").strip().lower()

        header, run, step = value(b"traceparent"), value(b"x-yuno-run"), value(b"x-yuno-step")
        match = TRACEPARENT.match(header)
        tokens = [(var, var.set(v)) for var, v in (
            (trace_id_var, match.group(1) if match else None), (traceparent_var, header if match else None),
            (run_id_var, run if UUID.match(run) else None), (step_id_var, step if UUID.match(step) else None))]
        try:
            await self.app(scope, receive, send)
        finally:
            for var, token in tokens:
                var.reset(token)


def tracer(service: str):  # noqa: ANN201
    """An OTel tracer for a stand-in: exporting over OTLP when OTEL_EXPORTER_OTLP_ENDPOINT is set, else a no-op."""
    from opentelemetry import trace

    endpoint = os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT", "")
    if not endpoint:
        return trace.NoOpTracer()
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor

    provider = TracerProvider(resource=Resource.create({"service.name": service}))
    provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(endpoint=f"{endpoint.rstrip('/')}/v1/traces")))
    return provider.get_tracer(service)


def caller_context():  # noqa: ANN201
    """The caller's trace context (from `traceparent`), as the parent for a stand-in's own span."""
    from opentelemetry import propagate

    header = traceparent_var.get()
    return propagate.extract({"traceparent": header} if header else {})
