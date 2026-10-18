"""Model gateway: the only path from any agent runtime to a model.

Speaks the Anthropic Messages API at /v1/messages. Modes: live (pass through + record), replay (answer
from Cassettes, fail loudly on a miss), scripted (tests define behaviour). It also meters tokens and cost,
enforces budgets and rate limits before each call, cleans requests for the target model, retries transient
upstream errors with backoff, and falls back on refusals.
"""

import asyncio
import json
import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response
from opentelemetry import propagate
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from pydantic import BaseModel
from sqlalchemy import func, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from yuno.db.events import emit
from yuno.db.models import AgentVersion, GatewayScript, ModelCall, Run, Step
from yuno.db.session import session_scope
from yuno.domain.models import AgentSpec, GatewayErrorCode, GatewayLimit, Limits, RuntimeProfile, StepStatus
from yuno.gateway import metrics, scripted
from yuno.gateway.anthropic_wire import (
    Usage,
    error_body,
    estimate_input_tokens,
    message_json,
    message_sse,
    parse_json_usage,
    parse_sse_usage,
    sse_message,
)
from yuno.gateway.cassettes import CassetteStore, cassette_key
from yuno.gateway.pricing import cost_usd, worst_case_usd
from yuno.gateway.spend import SpendLedger
from yuno.observability import tracing
from yuno.observability.logging import (
    get_logger,
    log_fields,
    register_secret,
    run_id_var,
    setup_logging,
    step_id_var,
)
from yuno.runtime import session_id_from
from yuno.settings import get_settings

log = get_logger("yuno.gateway")
settings = get_settings()
@asynccontextmanager
async def _lifespan(_: FastAPI) -> AsyncIterator[None]:
    setup_logging("gateway")
    register_secret(settings.anthropic_api_key.get_secret_value())
    metrics.init(settings.effective_gateway_mode)
    log.info("gateway starting", extra=log_fields(mode=settings.effective_gateway_mode))
    yield


app = FastAPI(title="Yuno model gateway", version="0.1.0", lifespan=_lifespan)

# Sampling parameters current Claude models reject with a 400 when non-default.
_STRIP_PARAMS = ("temperature", "top_p", "top_k")
_RETRYABLE = {429, 500, 502, 503, 504, 529}
_ATTEMPTS = 4
WARMUP_PURPOSE = "warmup"  # x-yuno-purpose of the agent runtime's warm-up prompt (runtime/opencode.py)


class GatewayRefusal(Exception):
    def __init__(self, status: int, kind: str, message: str, code: GatewayErrorCode,
                 headers: dict[str, str] | None = None, **detail: Any):
        self.status, self.kind, self.message, self.code, self.detail = status, kind, message, code, detail
        self.headers = headers or {}

    def response(self) -> JSONResponse:
        metrics.refusal(self.detail.get("yuno_limit"))  # S12: budget and rate-limit refusals, by their typed limit
        return JSONResponse(error_body(self.kind, self.message, self.code, **self.detail), status_code=self.status,
                            headers=self.headers)


@app.get("/healthz")
async def healthz() -> dict[str, Any]:
    # ISS-126: the ledger's total is reported so the ops panel shows what the daily budget counts.
    return {"status": "ok", "mode": settings.effective_gateway_mode,
            "spend_today_usd": SpendLedger(settings.spend_ledger_dir).spent()}


@app.get("/readyz")
async def readyz() -> dict[str, Any]:
    async with session_scope() as s:
        await s.execute(select(1))
    return {"status": "ready", "mode": settings.effective_gateway_mode, "checks": {"database": "ok"}}


@app.get("/metrics")
async def prometheus_metrics() -> Response:
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)


def clean_request(body: dict[str, Any]) -> dict[str, Any]:
    """Make a request valid for current models and enforce the no-visible-reasoning rule (C5)."""
    for p in _STRIP_PARAMS:
        body.pop(p, None)
    thinking = body.get("thinking")
    if isinstance(thinking, dict):
        display = thinking.get("display")
        if display in ("summarized", "updates"):
            raise GatewayRefusal(400, "invalid_request_error",
                                 "yuno_policy: thinking display must be 'omitted' (no visible reasoning)",
                                 GatewayErrorCode.policy)
        if thinking.get("type") in ("adaptive", "enabled"):
            thinking["display"] = "omitted"
            thinking.pop("budget_tokens", None)
            thinking["type"] = "adaptive"
    return body


class Attribution(BaseModel):
    """The Run, Step and Agent a model call belongs to, and what it is for."""

    run_id: uuid.UUID | None = None
    step_id: uuid.UUID | None = None
    purpose: str = "agent"
    agent: str | None = None
    agent_id: uuid.UUID | None = None
    agent_limits: Limits | None = None


async def _attribution(request: Request) -> Attribution:
    """Find the Run and Step a call belongs to: explicit Yuno headers, or the runtime's session header."""
    purpose = request.headers.get("x-yuno-purpose", "agent")
    # ISS-105: a malformed X-Yuno-Step or X-Yuno-Run raised ValueError from uuid.UUID, so the caller got a 500. The
    # headers are parsed up front and a bad one is refused as the caller's error, a 400 in the Messages API shape.
    try:
        run_hdr = uuid.UUID(request.headers["x-yuno-run"]) if request.headers.get("x-yuno-run") else None
        step_hdr = uuid.UUID(request.headers["x-yuno-step"]) if request.headers.get("x-yuno-step") else None
    except ValueError as exc:
        raise GatewayRefusal(400, "invalid_request_error", "X-Yuno-Run and X-Yuno-Step must be UUIDs",
                             GatewayErrorCode.invalid_attribution) from exc
    session_id = session_id_from(request.headers)
    async with session_scope() as s:
        step = None
        if step_hdr:
            step = await s.get(Step, step_hdr)
        if step is None and session_id:
            step = (await s.execute(select(Step).where(Step.session_id == session_id))).scalar_one_or_none()
        if step is None:
            return Attribution(run_id=run_hdr, purpose=purpose)
        version = await s.get(AgentVersion, step.agent_version_id)
        agent = AgentSpec.model_validate(version.spec) if version else None
        return Attribution(run_id=step.run_id, step_id=step.id, purpose=purpose,
                           agent=agent.name if agent else None, agent_id=version.agent_id if version else None,
                           agent_limits=agent.limits if agent else None)


# ISS-125: this module read the runtime's session header by its literal name, and skills/catalog.py and the
# orchestrator imported yuno.runtime.opencode, so code outside runtime/ named the adapter (AGENTS.md: only runtime/
# knows it exists). Root cause: the header name and the types had no neutral home. runtime/ now exports
# session_id_from() and the types, and callers use those; behaviour is unchanged.
# ISS-121: model-written bash in opencode-sandbox could call /v1/messages with no Run or Step headers, so no Run's
# limits metered it. ISS-123: the fix decided "is this the sandbox?" from the caller's IP (failing open when the lookup
# failed) and still trusted a forged x-yuno-step, so sandboxed code could bill another Run's Step. Root cause: one
# gateway served both trusted callers and the sandbox, and told them apart by network address. The sandbox now has
# its own gateway instance (GATEWAY_SANDBOX_ONLY=true, the only gateway on the sandbox network): it ignores every
# x-yuno-* header and attributes a call only through OpenCode's session header, to a Step that is running and
# belongs to a sandboxed Agent. Anything else is refused, so the check fails closed.
async def _sandbox_attribution(request: Request) -> Attribution | None:
    session_id = session_id_from(request.headers)
    if not session_id:
        return None
    async with session_scope() as s:
        step = (await s.execute(select(Step).where(Step.session_id == session_id))).scalar_one_or_none()
        if step is None or step.status != StepStatus.running:
            return None
        version = await s.get(AgentVersion, step.agent_version_id)
        agent = AgentSpec.model_validate(version.spec) if version else None
        if agent is None or agent.runtime_profile != RuntimeProfile.sandboxed:
            return None
        return Attribution(run_id=step.run_id, step_id=step.id, purpose="agent", agent=agent.name,
                           agent_id=version.agent_id, agent_limits=agent.limits)


def _sandbox_refusal() -> JSONResponse:
    log.warning("sandbox gateway refused a call that belongs to no running sandboxed Step")
    return JSONResponse(error_body("permission_error", "calls from the sandbox must belong to a running sandboxed Step",
                                   GatewayErrorCode.policy), status_code=403)


class _JoinRunTrace:
    """S12: put each model call in its Run's trace, under the Step's span, found from the call's attribution.

    ISS-106: as an `@app.middleware("http")` function the span closed when the response headers were ready, before
    the body was sent. As plain ASGI middleware the span wraps the whole exchange. The attribution is computed once
    here and shared with the handler through `request.state` (it used to run twice per call).
    """

    def __init__(self, app_: Any) -> None:
        self.app = app_

    async def __call__(self, scope: dict, receive: Any, send: Any) -> None:
        if scope["type"] != "http" or scope["path"] != "/v1/messages":
            await self.app(scope, receive, send)
            return
        if settings.gateway_sandbox_only:  # ISS-123: the sandbox instance never trusts attribution headers
            await self.app(scope, receive, send)
            return
        request = Request(scope)
        try:
            who = await _attribution(request)
        except GatewayRefusal as exc:
            await exc.response()(scope, receive, send)
            return
        request.state.yuno_attribution = who
        trace_id = await _run_trace_id(who.run_id) if who.run_id else None
        if not trace_id:
            with tracing.span("gateway.messages", propagate.extract(request.headers)):
                await self.app(scope, receive, send)
            return
        run_id_var.set(str(who.run_id))
        step_id_var.set(str(who.step_id) if who.step_id else None)
        with tracing.child_of_step("gateway.messages", trace_id, who.step_id, who.run_id):
            await self.app(scope, receive, send)


async def _run_trace_id(run_id: uuid.UUID) -> str | None:
    async with session_scope() as s:
        return (await s.execute(select(Run.trace_id).where(Run.id == run_id))).scalar_one_or_none()


app.add_middleware(_JoinRunTrace)


def _budget_refusal(message: str, limit: GatewayLimit) -> GatewayRefusal:
    return GatewayRefusal(400, "invalid_request_error", f"yuno_budget_exceeded: {message}",
                          GatewayErrorCode.budget_exceeded, yuno_limit=limit)


async def _check_budget(who: Attribution, model: str, body: dict[str, Any]) -> None:
    """Every budget and rate limit, checked before the model is called (never after)."""
    worst = worst_case_usd(model, estimate_input_tokens(body), int(body.get("max_tokens", 4096)))
    # The refusal is raised after the transaction commits, so its budget_exceeded / rate_limited event is kept.
    async with session_scope() as s:
        refusal = await _refusal(s, who, model, worst)
    if refusal is not None:
        raise refusal


async def _refusal(s: AsyncSession, who: Attribution, model: str, worst: float) -> GatewayRefusal | None:
    today = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    if settings.effective_gateway_mode == "live":
        spent_today = (await s.execute(select(func.coalesce(func.sum(ModelCall.cost_usd), 0))
                                       .where(ModelCall.created_at >= today, ModelCall.mode == "live"))).scalar()
        # The ledger outlives the database, so a fresh database doesn't reset today's spend.
        spent_today = max(float(spent_today), SpendLedger(settings.spend_ledger_dir).spent())
        if spent_today + worst > settings.daily_budget_usd:
            return _budget_refusal(f"daily budget ${settings.daily_budget_usd} reached", GatewayLimit.daily_cost)
    run = await s.get(Run, who.run_id) if who.run_id else None
    if run is None:
        return None
    limits = Limits(**run.limits).merged_with(who.agent_limits)

    async def refuse(limit: GatewayLimit, message: str, **data: Any) -> GatewayRefusal:
        await emit(s, run.id, "budget_exceeded", {"limit": limit, "model": model, "worst_case": worst, **data},
                   step_id=who.step_id)
        return _budget_refusal(message, limit)

    if limits.max_cost_usd is not None and float(run.cost_usd) + worst > limits.max_cost_usd:
        return await refuse(GatewayLimit.cost, f"run cost limit ${limits.max_cost_usd} would be exceeded",
                            spent=float(run.cost_usd), value=limits.max_cost_usd)
    if limits.max_tokens is not None and run.tokens_in + run.tokens_out >= limits.max_tokens:
        return await refuse(GatewayLimit.tokens, f"run token limit {limits.max_tokens} reached",
                            spent=run.tokens_in + run.tokens_out, value=limits.max_tokens)
    if who.agent_id is None or settings.effective_gateway_mode != "live":
        return None
    if limits.daily_cost_usd is not None:
        # ISS-077: an Agent's daily_cost_usd and model_calls_per_minute were stored but never checked. Both are
        # now enforced here, per Agent across all its Runs: today's cost of its Steps plus this call's worst
        # case, and a per-minute call counter in rate_counters. They bound real spend, so live mode only.
        agent_today = (await s.execute(
            select(func.coalesce(func.sum(ModelCall.cost_usd), 0)).select_from(ModelCall)
            .join(Step, Step.id == ModelCall.step_id).join(AgentVersion, AgentVersion.id == Step.agent_version_id)
            .where(AgentVersion.agent_id == who.agent_id, ModelCall.created_at >= today))).scalar()
        if float(agent_today) + worst > limits.daily_cost_usd:
            return await refuse(GatewayLimit.daily_cost, f"Agent daily cost limit ${limits.daily_cost_usd} would be exceeded",
                                spent=float(agent_today), value=limits.daily_cost_usd, scope="agent_daily")
    if limits.model_calls_per_minute is not None:
        count = (await s.execute(text(
            "INSERT INTO rate_counters (key, window_start, count) VALUES (:k, date_trunc('minute', now()), 1) "
            "ON CONFLICT (key, window_start) DO UPDATE SET count = rate_counters.count + 1 RETURNING count"),
            {"k": f"model_calls:agent:{who.agent_id}"})).scalar_one()
        if count > limits.model_calls_per_minute:
            now = datetime.now(UTC)
            wait = max(1, int(60 - now.second))
            await emit(s, run.id, "rate_limited", {"limit": "model_calls_per_minute",
                                                   "value": limits.model_calls_per_minute, "retry_after": wait},
                       step_id=who.step_id)
            return GatewayRefusal(429, "rate_limit_error",
                                  f"yuno_rate_limited: Agent limit {limits.model_calls_per_minute} model calls "
                                  "per minute", GatewayErrorCode.rate_limited, headers={"retry-after": str(wait)},
                                  yuno_limit=GatewayLimit.rate_limited)
    return None


async def _script_for(step_id: uuid.UUID | None, agent: str | None, run_id: uuid.UUID | None) -> tuple[str, list]:
    keys = [k for k in (f"step:{step_id}" if step_id else None, f"run:{run_id}" if run_id else None,
                        f"agent:{agent}" if agent else None, "default") if k]
    async with session_scope() as s:
        for key in keys:
            row = await s.get(GatewayScript, key)
            if row:
                return key, row.turns
    return "none", []


class Upstream(BaseModel):
    """One answer from the model (or the scripted stand-in), before the gateway decides to retry."""

    status: int
    content_type: str = "application/json"
    text: str
    retry_after: float | None = None


async def _with_retries(call: Callable[[], Awaitable[Upstream]]) -> tuple[Upstream, list[int]]:
    """Retry 429/5xx/529 with exponential backoff, honouring retry-after. Returns the answer and retried statuses."""
    delay = settings.gateway_retry_base_seconds
    retried: list[int] = []
    for attempt in range(_ATTEMPTS):
        answer = await call()
        if answer.status not in _RETRYABLE or attempt == _ATTEMPTS - 1:
            return answer, retried
        retried.append(answer.status)
        metrics.UPSTREAM_RETRIES.labels(status=str(answer.status)).inc()
        log.warning("model transient error, retrying", extra=log_fields(status=answer.status, attempt=attempt + 1))
        await asyncio.sleep(min(answer.retry_after if answer.retry_after is not None else delay, 20.0))
        delay *= 2
    raise RuntimeError("unreachable")


async def _call_anthropic(body: dict[str, Any], beta: str | None) -> tuple[Upstream, list[int]]:
    headers = {"x-api-key": settings.anthropic_api_key.get_secret_value(), "anthropic-version": "2023-06-01",
               "content-type": "application/json"}
    if beta:
        headers["anthropic-beta"] = beta
    async with httpx.AsyncClient(timeout=httpx.Timeout(300.0, connect=10.0)) as client:
        async def once() -> Upstream:
            resp = await client.post(f"{settings.anthropic_base_url}/v1/messages", json=body, headers=headers)
            after = resp.headers.get("retry-after")
            return Upstream(status=resp.status_code, content_type=resp.headers.get("content-type", ""),
                            text=resp.text, retry_after=float(after) if after else None)

        return await _with_retries(once)


def _usage(text_: str, streamed: bool) -> Usage:
    return parse_sse_usage(text_) if streamed else parse_json_usage(json.loads(text_))


async def _record(who: Attribution, mode, model, requested, key, usage: Usage, latency_ms, fell_back=False,
                  error=None, retries: list[int] | None = None) -> None:  # noqa: ANN001
    # Replayed and scripted calls are costed as if live, so eval reports show real cost per task.
    run_id, step_id = who.run_id, who.step_id
    cost_live = cost_usd(model, usage.input_tokens, usage.output_tokens, usage.cache_read, usage.cache_write)
    cost = cost_live
    if mode == "live":
        SpendLedger(settings.spend_ledger_dir).add(cost_live)
    metrics.LATENCY.labels(mode=mode).observe(latency_ms / 1000)
    async with session_scope() as s:
        s.add(ModelCall(run_id=run_id, step_id=step_id, purpose=who.purpose, mode=mode, model=model,
                        requested_model=requested, cassette_key=key, stop_reason=usage.stop_reason,
                        tokens_in=usage.input_tokens + usage.cache_read + usage.cache_write,
                        tokens_out=usage.output_tokens, cache_read=usage.cache_read,
                        cache_write=usage.cache_write, cost_usd=Decimal(str(round(cost_live, 6))),
                        latency_ms=latency_ms, retries=len(retries or []), fell_back=fell_back, error=error))
        tin = usage.input_tokens + usage.cache_read + usage.cache_write
        dec = Decimal(str(round(cost_live, 6)))
        if step_id:
            await s.execute(update(Step).where(Step.id == step_id).values(
                tokens_in=Step.tokens_in + tin, tokens_out=Step.tokens_out + usage.output_tokens,
                cost_usd=Step.cost_usd + dec))
        if run_id:
            await s.execute(update(Run).where(Run.id == run_id).values(
                tokens_in=Run.tokens_in + tin, tokens_out=Run.tokens_out + usage.output_tokens,
                cost_usd=Run.cost_usd + dec))
            if retries:
                await emit(s, run_id, "model_retry", {"model": model, "statuses": retries}, step_id=step_id)
            await emit(s, run_id, "model_call", {"model": model, "mode": mode, "tokens_in": tin,
                                                 "tokens_out": usage.output_tokens, "cost_usd": round(cost, 6),
                                                 "stop_reason": usage.stop_reason, "fell_back": fell_back,
                                                 "trace_id": tracing.current_trace_id()},
                       step_id=step_id)


async def _scripted(who: Attribution, body: dict[str, Any], requested: str, streamed: bool, started: float,
                    key: str, script_key: str, turns: list[dict[str, Any]]) -> Response:
    """Answer from the test script: error turns first (absorbed by the gateway's retries), then the content turn."""
    # ISS-078: an error turn was counted as an assistant turn, so the turn after it was served twice, and its
    # "times" counter was a process-global dict, so later Steps or tests with the same script saw no error. Error
    # turns now sit outside the turn index (scripted.plan_turn), and their repeats are served within this request by
    # the same retry loop that handles real upstream errors, so no state outlives the request.
    index = scripted.assistant_turns(body)
    if scripted.capture_enabled("scripted", settings.test_capture_prompts) and index == 0 and who.run_id:
        # S8: tests assert what reached the prompt; redacted
        async with session_scope() as s:
            await emit(s, who.run_id, "scripted_prompt", scripted.prompt_capture(body), step_id=who.step_id)
    errors, turn = scripted.plan_turn(turns, index)
    pending = [e for e in errors for _ in range(int(e.get("times", 1)))]
    if turn.get("sleep"):
        await asyncio.sleep(float(turn["sleep"]))

    def render(t: dict[str, Any], model: str) -> dict[str, Any]:
        return scripted.render_turn(scripted.resolve_placeholders(t, body), body, model)

    async def once() -> Upstream:
        if pending:
            e = pending.pop(0)
            return Upstream(status=int(e["status"]), retry_after=e.get("retry_after"),
                            text=json.dumps(error_body("overloaded_error", f"scripted {e['status']} ({script_key})")))
        return Upstream(status=200, text=json.dumps(render(turn, requested)))

    answer, retried = await _with_retries(once)
    if answer.status != 200:
        await _record(who, "scripted", requested, requested, key, Usage(), _ms(started),
                      error=f"http {answer.status}", retries=retried)
        return Response(answer.text, status_code=answer.status, media_type="application/json")
    message, model, fell_back = json.loads(answer.text), requested, False
    if message["stop_reason"] == "refusal" and requested != settings.fallback_model:
        model, fell_back = settings.fallback_model, True
        try:
            await _check_budget(who, model, body)
        except GatewayRefusal as exc:
            return exc.response()
        message = render(turn.get("fallback") or {"text": "Done."}, model)
    await _record(who, "scripted", model, requested, key, parse_json_usage(message), _ms(started),
                  fell_back=fell_back, retries=retried)
    return Response(message_sse(message) if streamed else json.dumps(message),
                    media_type="text/event-stream" if streamed else "application/json")


def _ms(started: float) -> int:
    return int((time.monotonic() - started) * 1000)


@app.post("/v1/messages")
async def messages(request: Request) -> Response:
    started = time.monotonic()
    body: dict[str, Any] = await request.json()
    streamed = bool(body.get("stream"))
    requested = body.get("model", settings.default_agent_model)
    if settings.gateway_sandbox_only:
        sandboxed = await _sandbox_attribution(request)
        if sandboxed is None and request.headers.get("x-yuno-purpose") != WARMUP_PURPOSE:
            return _sandbox_refusal()
        who = sandboxed or Attribution(purpose=WARMUP_PURPOSE)
    else:
        who = getattr(request.state, "yuno_attribution", None) or await _attribution(request)
    # ISS-080: the runtime's warm-up prompt gets a canned answer, with no model call and no metering.
    # ISS-086: any request with the warm-up header got it, even one attributed to a Run or Step, so an Agent's calls
    # could skip budgets and metering. Only a call that belongs to no Run and no Step is a warm-up now.
    if who.purpose == WARMUP_PURPOSE and who.run_id is None and who.step_id is None:
        message = message_json(requested, [{"type": "text", "text": "ok"}], "end_turn", 1, 1)
        return Response(message_sse(message) if streamed else json.dumps(message),
                        media_type="text/event-stream" if streamed else "application/json")
    mode = settings.effective_gateway_mode
    key = cassette_key(body)
    try:
        body = clean_request(body)
        await _check_budget(who, requested, body)
    except GatewayRefusal as exc:
        return exc.response()

    media = "text/event-stream" if streamed else "application/json"
    store = CassetteStore(settings.cassette_dir)

    if mode == "scripted":
        script_key, turns = await _script_for(who.step_id, who.agent, who.run_id)
        if not scripted.plan_turn(turns, scripted.assistant_turns(body))[1].get("replay"):
            return await _scripted(who, body, requested, streamed, started, key, script_key, turns)
        mode = "replay"  # a test asks for this one request to be answered as in replay mode

    if mode == "replay":
        record = store.get(key)
        if record is None:
            msg = f"cassette_miss: no recording for request key {key} (model {requested}); run make eval-record"
            log.error("cassette miss", extra=log_fields(key=key, model=requested))
            metrics.CASSETTE_MISSES.inc()
            async with session_scope() as s:
                await emit(s, who.run_id, "cassette_miss", {"key": key, "model": requested}, step_id=who.step_id)
            # ISS-071: a miss answered 409, which the runtime's model client treats as retryable, so one missing
            # Cassette cost 70-100 s of backoff before the Step failed. A 400 is final: the client gives up at once,
            # and the typed `yuno_error` lets the worker fail the Run as cassette_miss without reading the text.
            return JSONResponse(error_body("invalid_request_error", msg, GatewayErrorCode.cassette_miss),
                                status_code=400)
        text_ = record["response"]
        rec_streamed = record.get("streamed", True)
        if rec_streamed != streamed:  # replay in the shape the client asked for
            message = record.get("message") or {}
            text_ = message_sse(message) if streamed else json.dumps(message)
        await _record(who, "replay", record.get("model", requested), requested, key,
                      _usage(record["response"], rec_streamed), _ms(started), fell_back=record.get("fell_back", False))
        return Response(text_, media_type=media)

    # live
    beta = request.headers.get("anthropic-beta")
    model = requested
    answer, retried = await _call_anthropic(body, beta)
    fell_back = False
    if answer.status == 200:
        usage = _usage(answer.text, streamed)
        if usage.stop_reason == "refusal" and model != settings.fallback_model:
            log.warning("refusal, falling back", extra=log_fields(model=model, fallback=settings.fallback_model))
            model, fell_back = settings.fallback_model, True
            # ISS-076: the fallback call skipped the budget check, so a refusal could buy a pricier model call past
            # the Run's cost limit. The fallback is now checked like any call, with its own model's worst case.
            try:
                await _check_budget(who, model, body)
            except GatewayRefusal as exc:
                return exc.response()
            answer, more = await _call_anthropic(dict(body, model=model), beta)
            retried += more
    if answer.status != 200:
        await _record(who, "live", model, requested, key, Usage(), _ms(started), error=f"http {answer.status}",
                      retries=retried)
        return Response(answer.text, status_code=answer.status, media_type=answer.content_type or "application/json")
    usage = _usage(answer.text, streamed)
    # ISS-050: a streamed call was recorded with message=None, so replaying it to a non-streamed request
    # answered "{}". Root cause: only JSON responses were parsed into a message. The SSE events are now
    # assembled into the same message, so replay can render either shape from any recording.
    message = sse_message(answer.text) if streamed else json.loads(answer.text)
    store.put(key, {"key": key, "model": model, "requested_model": requested, "streamed": streamed,
                    "fell_back": fell_back, "recorded_at": datetime.now(UTC).isoformat(),
                    "response": answer.text, "message": message})
    await _record(who, "live", model, requested, key, usage, _ms(started), fell_back=fell_back, retries=retried)
    return Response(answer.text, media_type=media)
