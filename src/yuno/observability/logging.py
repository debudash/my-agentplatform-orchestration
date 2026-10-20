"""Structured JSON logging with correlation IDs and secret redaction."""

import contextvars
import json
import logging
import re
import sys
from datetime import UTC, datetime
from typing import Any

from opentelemetry import trace

run_id_var: contextvars.ContextVar[str | None] = contextvars.ContextVar("run_id", default=None)
step_id_var: contextvars.ContextVar[str | None] = contextvars.ContextVar("step_id", default=None)
trace_id_var: contextvars.ContextVar[str | None] = contextvars.ContextVar("trace_id", default=None)

# ISS-138: ISS-134 excused any digits dash-joined to a hex letter, so "card-4111111111111111" escaped redaction.
# A card number is again 13-19 digits on word boundaries; only a run that starts or ends inside a full
# 8-4-4-4-12 UUID ("M-05 13801234-a5ed-...") is excused, which a card number in any other form never is.
_HEX, _G4 = "[0-9A-Fa-f]", "[0-9A-Fa-f]{4}"
_PAN = (r"\b(?!"
        rf"(?={_HEX}{{8}}-{_G4}-{_G4}-{_G4}-{_HEX}{{12}}\b)"
        rf"|(?<={_HEX}{{8}}-)(?={_G4}-{_G4}-{_G4}-{_HEX}{{12}}\b)"
        rf"|(?<={_HEX}{{8}}-{_G4}-)(?={_G4}-{_G4}-{_HEX}{{12}}\b)"
        rf"|(?<={_HEX}{{8}}-{_G4}-{_G4}-)(?={_G4}-{_HEX}{{12}}\b)"
        rf"|(?<={_HEX}{{8}}-{_G4}-{_G4}-{_G4}-)(?={_HEX}{{12}}\b)"
        r")(?:\d[ -]?){12,18}\d\b"
        rf"(?!-{_G4}-{_G4}-{_G4}-{_HEX}{{12}}\b|-{_G4}-{_G4}-{_HEX}{{12}}\b|-{_G4}-{_HEX}{{12}}\b|-{_HEX}{{12}}\b)")
# Patterns for secrets that must never reach logs, traces or fixtures.
_SECRET_PATTERNS = [
    (re.compile(r"sk-ant-[A-Za-z0-9_\-]{8,}"), "sk-ant-***"),
    (re.compile(r"/bot\d{5,}:[A-Za-z0-9_\-]{20,}"), "/bot***"),
    (re.compile(r"\b\d{5,}:[A-Za-z0-9_\-]{30,}\b"), "***telegram-token***"),
    # ISS-100: "Authorization: Bearer <token>" kept the token, because the value stopped at the first space and
    # only the scheme word was masked. An optional scheme (Bearer, Basic, ...) is now matched before the value,
    # so the credential after it is the part replaced.
    (re.compile(r"(?i)(x-api-key|authorization|x-telegram-bot-api-secret-token)(\"?\s*[:=]\s*\"?)"
                r"(?:(?:bearer|basic|token|bot)\s+)?[^\s\",}]+"), r"\1\2***"),
    # ISS-134: a UUID with all-digit leading groups ("56374379-4389-4823-9a1c-...") read as a 13-19 digit card
    # number, so a Handoff quoting Proposed Action IDs failed the committed-Cassette secret scan. Positions inside
    # a full UUID are excused (_PAN, narrowed by ISS-138).
    (re.compile(_PAN), "***pan***"),
]
_extra_secrets: set[str] = set()


def register_secret(value: str) -> None:
    """Redact this exact value wherever it appears (e.g. configured tokens)."""
    if value and len(value) >= 8:
        _extra_secrets.add(value)


def redact(text: str) -> str:
    for secret in _extra_secrets:
        text = text.replace(secret, "***")
    for pattern, repl in _SECRET_PATTERNS:
        text = pattern.sub(repl, text)
    return text


def redact_obj(obj: Any) -> Any:
    """Redact every string inside a JSON-like structure."""
    if isinstance(obj, str):
        return redact(obj)
    if isinstance(obj, dict):
        return {k: redact_obj(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [redact_obj(v) for v in obj]
    return obj


def current_trace_id() -> str | None:
    """The active span's trace ID (the one source for it; `tracing` re-exports it)."""
    ctx = trace.get_current_span().get_span_context()
    return format(ctx.trace_id, "032x") if ctx.is_valid else None


class JsonFormatter(logging.Formatter):
    def __init__(self, service: str):
        super().__init__()
        self.service = service

    def format(self, record: logging.LogRecord) -> str:
        entry: dict[str, Any] = {
            "ts": datetime.now(UTC).isoformat(),
            "level": record.levelname.lower(),
            "service": self.service,
            "logger": record.name,
            "msg": record.getMessage(),
            "run_id": run_id_var.get(),
            "step_id": step_id_var.get(),
            "trace_id": trace_id_var.get() or current_trace_id(),
        }
        fields = getattr(record, "fields", None)
        if fields:
            entry.update(fields)
        if record.exc_info:
            entry["exc"] = self.formatException(record.exc_info)
        return redact(json.dumps(entry, default=str))


def setup_logging(service: str, level: str = "INFO") -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter(service))
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(level)
    # httpx logs full request URLs at INFO; Telegram puts the bot token in the URL path.
    for noisy in ("httpx", "httpcore", "uvicorn.access"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    # Every logger reaches the one redacting JSON handler: uvicorn's own handlers are dropped, not kept beside it.
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        logger = logging.getLogger(name)
        logger.handlers[:] = []
        logger.propagate = True


def get_logger(name: str) -> logging.Logger:
    return logging.getLogger(name)


def log_fields(**fields: Any) -> dict[str, Any]:
    return {"fields": fields}
