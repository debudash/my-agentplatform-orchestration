"""OpenTelemetry tracing: one trace per Run, carried across API, worker, gateway, tools and routing.

Run.trace_id is a real OTel trace ID. The Run's root span ("run") has a span ID derived from the Run ID, and
each Step's span one derived from the Step ID, so a service that only knows the Step (the gateway and the tools
server, which OpenCode calls without a traceparent) can still attach its spans under the right parent.

ISS-104: the SDK provider and httpx auto-instrumentation used to run in every service, and the instrumentation put
our `traceparent` on every outgoing call, Anthropic and Telegram included. Now the SDK (and FastAPI
instrumentation) is installed only when OTEL_EXPORTER_OTLP_ENDPOINT is set. Without it, spans are plain span
contexts that cost nothing but keep the trace ID flowing. Either way, `traceparent` is added by `headers_for` only
for the platform's own services (the host allowlist), never by a global hook.
"""

import contextvars
import secrets
import uuid
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from functools import lru_cache
from typing import Any
from urllib.parse import urlsplit

from opentelemetry import context as otel_context
from opentelemetry import propagate, trace
from opentelemetry.trace import INVALID_SPAN, NonRecordingSpan, Span, SpanContext, TraceFlags

from yuno.observability.logging import current_trace_id, trace_id_var
from yuno.settings import get_settings

__all__ = ["current_trace_id", "setup_tracing", "start_run_trace", "step_span", "child_of_step", "span",
           "headers_for", "span_id_for"]

# Health, readiness and scrape requests would flood the trace store; they are never traced. The gateway's
# /v1/messages is traced by its own middleware instead: OpenCode sends no traceparent, so the automatic span would
# start a trace of its own.
EXCLUDED_URLS = "healthz,readyz,metrics,v1/messages"
_SAMPLED = TraceFlags(TraceFlags.SAMPLED)
_forced_ids: contextvars.ContextVar[tuple[int | None, int | None]] = contextvars.ContextVar(
    "forced_ids", default=(None, None))
_service: str | None = None
_sdk = False  # True once the SDK provider (with its exporter) is installed


def setup_tracing(service: str, app: Any = None) -> None:
    """Set tracing up once per process, and for the FastAPI `app` if given.

    Only a service's entry point calls this (`yuno.cli`, the worker's main, the tools app factory), never an
    import: an importing process (a test, a script) keeps its own trace context (ISS-101)."""
    global _service, _sdk
    if _service is None:
        _service = service
        endpoint = get_settings().otel_exporter_otlp_endpoint
        if endpoint:
            from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
            from opentelemetry.sdk.resources import Resource
            from opentelemetry.sdk.trace import TracerProvider
            from opentelemetry.sdk.trace.export import BatchSpanProcessor
            from opentelemetry.sdk.trace.id_generator import RandomIdGenerator

            class _IdGenerator(RandomIdGenerator):
                """Random IDs, except where a Run or Step span must have the ID derived from its row."""

                def generate_span_id(self) -> int:
                    return _forced_ids.get()[1] or super().generate_span_id()

                def generate_trace_id(self) -> int:
                    return _forced_ids.get()[0] or super().generate_trace_id()

            provider = TracerProvider(resource=Resource.create({"service.name": f"yuno-{service}"}),
                                      id_generator=_IdGenerator())
            provider.add_span_processor(BatchSpanProcessor(
                OTLPSpanExporter(endpoint=f"{endpoint.rstrip('/')}/v1/traces")))
            trace.set_tracer_provider(provider)
            _sdk = True
    if app is not None and not getattr(app, "_yuno_traced", False):
        app._yuno_traced = True
        if _sdk:
            from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor

            FastAPIInstrumentor.instrument_app(app, excluded_urls=EXCLUDED_URLS)
        else:
            app.add_middleware(TraceContextMiddleware)


class TraceContextMiddleware:
    """Without the SDK: make an incoming W3C `traceparent` the current context, so a Run started here joins it."""

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: dict, receive: Any, send: Any) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        carrier = {k.decode("latin-1"): v.decode("latin-1") for k, v in scope.get("headers") or []
                   if k in (b"traceparent", b"tracestate")}
        if not carrier:
            await self.app(scope, receive, send)
            return
        token = otel_context.attach(propagate.extract(carrier))
        try:
            await self.app(scope, receive, send)
        finally:
            otel_context.detach(token)


def tracer() -> trace.Tracer:
    return trace.get_tracer("yuno")


def span_id_for(row_id: uuid.UUID) -> int:
    """The span ID of a Run's or Step's span: the first 8 bytes of its ID (never zero)."""
    return int.from_bytes(row_id.bytes[:8], "big") or 1


def format_trace_id(trace_id: int) -> str:
    return format(trace_id, "032x")


def _random_trace_id() -> int:
    return int(secrets.token_hex(16), 16) or 1


def _open(name: str, parent: otel_context.Context | None, span_id: int | None = None,
          attributes: Mapping[str, Any] | None = None, trace_id: int | None = None) -> Span:
    """A span under `parent`: a real SDK span when exporting, else just a span context with the right IDs."""
    if _sdk:
        token = _forced_ids.set((trace_id, span_id))
        try:
            return tracer().start_span(name, context=parent, attributes=attributes)
        finally:
            _forced_ids.reset(token)
    parent_ctx = trace.get_current_span(parent).get_span_context()
    tid = parent_ctx.trace_id if parent_ctx.is_valid else trace_id
    if not tid:
        return INVALID_SPAN
    return NonRecordingSpan(SpanContext(trace_id=tid, span_id=span_id or (int(secrets.token_hex(8), 16) or 1),
                                        is_remote=False, trace_flags=_SAMPLED))


def start_run_trace(run_id: uuid.UUID) -> str:
    """Record the Run's root span and return its trace ID: the current request's trace, or a new one."""
    parent = trace.get_current_span().get_span_context()
    forced_trace = None if parent.is_valid else _random_trace_id()
    root = _open("run", None, span_id_for(run_id), {"yuno.run_id": str(run_id)}, trace_id=forced_trace)
    root.end()
    ctx = root.get_span_context()
    return format_trace_id(ctx.trace_id if ctx.is_valid else parent.trace_id if parent.is_valid else forced_trace)


def _remote(trace_id: str, span_id: int) -> otel_context.Context:
    parent = SpanContext(trace_id=int(trace_id, 16), span_id=span_id, is_remote=True, trace_flags=_SAMPLED)
    return trace.set_span_in_context(NonRecordingSpan(parent))


@contextmanager
def _current(span_: Span, trace_id: str | None) -> Iterator[Span]:
    log_token = trace_id_var.set(trace_id) if trace_id else None
    try:
        with trace.use_span(span_, end_on_exit=True):
            yield span_
    finally:
        if log_token is not None:
            trace_id_var.reset(log_token)


@contextmanager
def step_span(name: str, trace_id: str, run_id: uuid.UUID, step_id: uuid.UUID,
              attributes: Mapping[str, Any] | None = None) -> Iterator[Span]:
    """The worker's span for one Step: a child of the Run's root span, with the Step-derived span ID."""
    attrs = {"yuno.run_id": str(run_id), "yuno.step_id": str(step_id), **(attributes or {})}
    with _current(_open(name, _remote(trace_id, span_id_for(run_id)), span_id_for(step_id), attrs), trace_id) as s:
        yield s


@contextmanager
def child_of_step(name: str, trace_id: str | None, step_id: uuid.UUID | None, run_id: uuid.UUID | None = None,
                  attributes: Mapping[str, Any] | None = None) -> Iterator[Span]:
    """A span another service opens for work it attributed to a Step (or only a Run): joins the Run's trace."""
    parent = span_id_for(step_id) if step_id else span_id_for(run_id) if run_id else 1
    attrs = {k: str(v) for k, v in (("yuno.run_id", run_id), ("yuno.step_id", step_id)) if v}
    with _current(_open(name, _remote(trace_id, parent) if trace_id else None, None,
                        {**attrs, **(attributes or {})}), trace_id) as s:
        yield s


@contextmanager
def span(name: str, parent: otel_context.Context | None = None) -> Iterator[Span]:
    """A span under `parent` (default: the current context); nothing at all when there is no trace to join."""
    with _current(_open(name, parent), None) as s:
        yield s


@lru_cache
def _internal_hosts() -> frozenset[str]:
    s = get_settings()
    urls = (s.api_url, s.gateway_url, s.tools_url, s.opencode_url, s.opencode_sandbox_url, s.routing_url,
            s.provider_sandbox_url)
    return frozenset(h for h in (urlsplit(u).hostname for u in urls) if h)


def headers_for(url: str, headers: Mapping[str, str] | None = None) -> dict[str, str]:
    """`headers` plus the current W3C trace context, only when `url` is one of the platform's own services."""
    carrier = dict(headers or {})
    if urlsplit(url).hostname in _internal_hosts():
        propagate.inject(carrier)
    return carrier
