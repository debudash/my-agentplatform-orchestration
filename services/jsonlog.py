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
TRACEPARENT = re.compile(r"^00-([0-9a-f]{32})-([0-9a-f]{16})-[0-9a-f]{2}$")

_SECRET_PATTERNS = [
    (re.compile(r"sk-ant-[A-Za-z0-9_\-]{8,}"), "sk-ant-***"),
    (re.compile(r"/bot\d{5,}:[A-Za-z0-9_\-]{20,}"), "/bot***"),
    (re.compile(r"\b\d{5,}:[A-Za-z0-9_\-]{30,}\b"), "***telegram-token***"),
    # The credential after an optional scheme is masked (ISS-100 on the platform side).
    (re.compile(r"(?i)(x-api-key|authorization|x-telegram-bot-api-secret-token)(\"?\s*[:=]\s*\"?)"
                r"(?:(?:bearer|basic|token|bot)\s+)?[^\s\",}]+"), r"\1\2***"),
    (re.compile(r"\b(?:\d[ -]?){13,19}\b"), "***pan***"),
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
                 "logger": record.name, "msg": record.getMessage(), "trace_id": trace_id_var.get(),
                 **getattr(record, "fields", {})}
        if record.exc_info:
            entry["exc"] = self.formatException(record.exc_info)
        return redact(json.dumps(entry, default=str))


class TraceparentMiddleware:
    """ASGI middleware: keep the caller's W3C trace context for this request's log lines and records."""

    def __init__(self, app) -> None:  # noqa: ANN001
        self.app = app

    async def __call__(self, scope, receive, send) -> None:  # noqa: ANN001
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        header = dict(scope.get("headers") or []).get(b"traceparent", b"").decode("latin-1").strip().lower()
        match = TRACEPARENT.match(header)
        tokens = (trace_id_var.set(match.group(1) if match else None), traceparent_var.set(header if match else None))
        try:
            await self.app(scope, receive, send)
        finally:
            trace_id_var.reset(tokens[0])
            traceparent_var.reset(tokens[1])
