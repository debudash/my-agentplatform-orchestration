"""OpenTelemetry tracing: one trace per Run, carried across API, worker, gateway, tools and routing.

Run.trace_id is a real OTel trace ID. The Run's root span ("run") has a span ID derived from the Run ID, and
each Step's span one derived from the Step ID, so a service that only knows the Step (the gateway and the tools
server, which OpenCode calls without a traceparent) can still attach its spans under the right parent. Spans are
exported over OTLP HTTP only when OTEL_EXPORTER_OTLP_ENDPOINT is set; otherwise nothing leaves the process.
"""

import contextvars
import secrets
import uuid
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from typing import Any

from opentelemetry import context as otel_context
from opentelemetry import propagate, trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.id_generator import RandomIdGenerator
from opentelemetry.trace import NonRecordingSpan, Span, SpanContext, TraceFlags

from yuno.observability.logging import trace_id_var
from yuno.settings import get_settings

# Health, readiness and scrape requests would flood the trace store; they are never traced. The gateway's
# /v1/messages is traced by its own middleware instead: OpenCode sends no traceparent, so the automatic span would
# start a trace of its own.
EXCLUDED_URLS = "healthz,readyz,metrics,v1/messages"
_forced_ids: contextvars.ContextVar[tuple[int | None, int | None]] = contextvars.ContextVar(
    "forced_ids", default=(None, None))
_service: str | None = None


class _IdGenerator(RandomIdGenerator):
    """Random IDs, except where a Run or Step span must have the ID derived from its row."""

    def generate_span_id(self) -> int:
        return _forced_ids.get()[1] or super().generate_span_id()

    def generate_trace_id(self) -> int:
        return _forced_ids.get()[0] or super().generate_trace_id()


def setup_tracing(service: str, app: Any = None) -> None:
    """Install the tracer provider once per process; instrument httpx, and the FastAPI `app` if given.

    Only a service's entry point calls this (`yuno.cli`, the worker's main, the tools app factory), never an
    import: an importing process (a test, a script) keeps its own httpx and trace context (ISS-101)."""
    global _service
    if _service is None:
        _service = service
        provider = TracerProvider(resource=Resource.create({"service.name": f"yuno-{service}"}),
                                  id_generator=_IdGenerator())
        endpoint = get_settings().otel_exporter_otlp_endpoint
        if endpoint:
            from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
            from opentelemetry.sdk.trace.export import BatchSpanProcessor

            provider.add_span_processor(BatchSpanProcessor(
                OTLPSpanExporter(endpoint=f"{endpoint.rstrip('/')}/v1/traces")))
        trace.set_tracer_provider(provider)
        from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor

        HTTPXClientInstrumentor().instrument()
    if app is not None and not getattr(app, "_is_instrumented_by_opentelemetry", False):
        from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor

        FastAPIInstrumentor.instrument_app(app, excluded_urls=EXCLUDED_URLS)


def tracer() -> trace.Tracer:
    return trace.get_tracer("yuno")


def span_id_for(row_id: uuid.UUID) -> int:
    """The span ID of a Run's or Step's span: the first 8 bytes of its ID (never zero)."""
    return int.from_bytes(row_id.bytes[:8], "big") or 1


def format_trace_id(trace_id: int) -> str:
    return format(trace_id, "032x")


def current_trace_id() -> str | None:
    ctx = trace.get_current_span().get_span_context()
    return format_trace_id(ctx.trace_id) if ctx.is_valid else None


def start_run_trace(run_id: uuid.UUID) -> str:
    """Record the Run's root span and return its trace ID: the current request's trace, or a new one."""
    parent = trace.get_current_span().get_span_context()
    forced_trace = None if parent.is_valid else (int(secrets.token_hex(16), 16) or 1)
    token = _forced_ids.set((forced_trace, span_id_for(run_id)))
    try:
        span = tracer().start_span("run", attributes={"yuno.run_id": str(run_id)})
    finally:
        _forced_ids.reset(token)
    span.end()
    ctx = span.get_span_context()
    # Without setup_tracing (a script, a test process) spans are no-ops: the ID is still a valid trace ID.
    return format_trace_id(ctx.trace_id if ctx.is_valid else parent.trace_id if parent.is_valid else forced_trace)


def _remote(trace_id: str, span_id: int) -> otel_context.Context:
    parent = SpanContext(trace_id=int(trace_id, 16), span_id=span_id, is_remote=True,
                         trace_flags=TraceFlags(TraceFlags.SAMPLED))
    return trace.set_span_in_context(NonRecordingSpan(parent))


@contextmanager
def step_span(name: str, trace_id: str, run_id: uuid.UUID, step_id: uuid.UUID,
              attributes: Mapping[str, Any] | None = None) -> Iterator[Span]:
    """The worker's span for one Step: a child of the Run's root span, with the Step-derived span ID."""
    token = _forced_ids.set((None, span_id_for(step_id)))
    try:
        span = tracer().start_span(name, context=_remote(trace_id, span_id_for(run_id)),
                                   attributes={"yuno.run_id": str(run_id), "yuno.step_id": str(step_id),
                                               **(attributes or {})})
    finally:
        _forced_ids.reset(token)
    log_token = trace_id_var.set(trace_id)
    try:
        with trace.use_span(span, end_on_exit=True):
            yield span
    finally:
        trace_id_var.reset(log_token)


@contextmanager
def child_of_step(name: str, trace_id: str, step_id: uuid.UUID | None, run_id: uuid.UUID | None = None,
                  attributes: Mapping[str, Any] | None = None) -> Iterator[Span]:
    """A span another service opens for work it attributed to a Step (or only a Run): joins the Run's trace."""
    parent = span_id_for(step_id) if step_id else span_id_for(run_id) if run_id else 1
    attrs = {k: str(v) for k, v in (("yuno.run_id", run_id), ("yuno.step_id", step_id)) if v}
    log_token = trace_id_var.set(trace_id)
    try:
        with tracer().start_as_current_span(name, context=_remote(trace_id, parent) if trace_id else None,
                                            attributes={**attrs, **(attributes or {})}) as span:
            yield span
    finally:
        trace_id_var.reset(log_token)


def inject_headers(headers: dict[str, str] | None = None) -> dict[str, str]:
    """The current trace context as W3C `traceparent` headers (for calls httpx instrumentation doesn't cover)."""
    carrier = dict(headers or {})
    propagate.inject(carrier)
    return carrier
