"""Model gateway: the only path from any agent runtime to a model.

Speaks the Anthropic Messages API at /v1/messages. Modes: live (pass through + record), replay (answer
from Cassettes, fail loudly on a miss), scripted (tests define behaviour). It also meters tokens and cost,
enforces budgets before each call, cleans requests for the target model, and falls back on refusals.
"""

import asyncio
import json
import time
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel
from sqlalchemy import func, select, update

from yuno.db.events import emit
from yuno.db.models import AgentVersion, GatewayScript, ModelCall, Run, Step
from yuno.db.session import session_scope
from yuno.domain.models import GatewayErrorCode, Limits
from yuno.gateway import scripted
from yuno.gateway.anthropic_wire import (
    Usage,
    error_body,
    estimate_input_tokens,
    message_sse,
    parse_json_usage,
    parse_sse_usage,
    sse_message,
)
from yuno.gateway.cassettes import CassetteStore, cassette_key
from yuno.gateway.pricing import cost_usd, worst_case_usd
from yuno.gateway.spend import SpendLedger
from yuno.observability.logging import get_logger, log_fields, register_secret, setup_logging
from yuno.settings import get_settings

log = get_logger("yuno.gateway")
settings = get_settings()
@asynccontextmanager
async def _lifespan(_: FastAPI) -> AsyncIterator[None]:
    setup_logging("gateway")
    register_secret(settings.anthropic_api_key.get_secret_value())
    log.info("gateway starting", extra=log_fields(mode=settings.effective_gateway_mode))
    yield


app = FastAPI(title="Yuno model gateway", version="0.1.0", lifespan=_lifespan)
_error_counts: dict[tuple[str, int], int] = {}

# Sampling parameters current Claude models reject with a 400 when non-default.
_STRIP_PARAMS = ("temperature", "top_p", "top_k")
_RETRYABLE = {429, 500, 502, 503, 504, 529}


class GatewayRefusal(Exception):
    def __init__(self, status: int, kind: str, message: str, code: GatewayErrorCode, **detail: Any):
        self.status, self.kind, self.message, self.code, self.detail = status, kind, message, code, detail


@app.get("/healthz")
async def healthz() -> dict[str, str]:
    return {"status": "ok", "mode": settings.effective_gateway_mode}


@app.get("/readyz")
async def readyz() -> dict[str, str]:
    async with session_scope() as s:
        await s.execute(select(1))
    return {"status": "ready", "mode": settings.effective_gateway_mode}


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


async def _attribution(request: Request) -> Attribution:
    """Find the Run and Step a call belongs to: OpenCode's session header, or explicit Yuno headers."""
    purpose = request.headers.get("x-yuno-purpose", "agent")
    run_hdr, step_hdr = request.headers.get("x-yuno-run"), request.headers.get("x-yuno-step")
    if step_hdr:
        async with session_scope() as s:
            step = await s.get(Step, uuid.UUID(step_hdr))
            if step:
                return Attribution(run_id=step.run_id, step_id=step.id, purpose=purpose)
    session_id = request.headers.get("x-opencode-session-id")
    if session_id:
        async with session_scope() as s:
            row = (await s.execute(select(Step).where(Step.session_id == session_id))).scalar_one_or_none()
            if row:
                agent = await s.get(AgentVersion, row.agent_version_id)
                return Attribution(run_id=row.run_id, step_id=row.id, purpose=purpose,
                                   agent=agent.spec.get("name") if agent else None)
    return Attribution(run_id=uuid.UUID(run_hdr) if run_hdr else None, purpose=purpose)


async def _check_budget(run_id: uuid.UUID | None, model: str, body: dict[str, Any]) -> None:
    worst = worst_case_usd(model, estimate_input_tokens(body), int(body.get("max_tokens", 4096)))
    async with session_scope() as s:
        today = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
        spent_today = (await s.execute(select(func.coalesce(func.sum(ModelCall.cost_usd), 0))
                                       .where(ModelCall.created_at >= today, ModelCall.mode == "live"))).scalar()
        # The ledger outlives the database, so a fresh database doesn't reset today's spend.
        spent_today = max(float(spent_today), SpendLedger(settings.spend_ledger_dir).spent())
        if settings.effective_gateway_mode == "live" and spent_today + worst > settings.daily_budget_usd:
            raise GatewayRefusal(400, "invalid_request_error",
                                 f"yuno_budget_exceeded: daily budget ${settings.daily_budget_usd} reached",
                                 GatewayErrorCode.budget_exceeded, yuno_limit="cost")
        if run_id is None:
            return
        run = await s.get(Run, run_id)
        if run is None:
            return
        limit = Limits(**run.limits).max_cost_usd
        if limit is not None and float(run.cost_usd) + worst > limit:
            await emit(s, run_id, "budget_exceeded", {"spent": float(run.cost_usd), "worst_case": worst,
                                                      "limit": limit})
            raise GatewayRefusal(400, "invalid_request_error",
                                 f"yuno_budget_exceeded: run cost limit ${limit} would be exceeded",
                                 GatewayErrorCode.budget_exceeded, yuno_limit="cost")


async def _script_for(step_id: uuid.UUID | None, agent: str | None, run_id: uuid.UUID | None) -> tuple[str, list]:
    keys = [k for k in (f"step:{step_id}" if step_id else None, f"run:{run_id}" if run_id else None,
                        f"agent:{agent}" if agent else None, "default") if k]
    async with session_scope() as s:
        for key in keys:
            row = await s.get(GatewayScript, key)
            if row:
                return key, row.turns
    return "none", []


async def _call_anthropic(body: dict[str, Any], beta: str | None) -> tuple[int, str, str]:
    """Call Anthropic with retry/backoff on transient errors. Returns (status, content_type, text)."""
    headers = {"x-api-key": settings.anthropic_api_key.get_secret_value(), "anthropic-version": "2023-06-01",
               "content-type": "application/json"}
    if beta:
        headers["anthropic-beta"] = beta
    delay = 1.0
    async with httpx.AsyncClient(timeout=httpx.Timeout(300.0, connect=10.0)) as client:
        for attempt in range(4):
            resp = await client.post(f"{settings.anthropic_base_url}/v1/messages", json=body, headers=headers)
            if resp.status_code not in _RETRYABLE or attempt == 3:
                return resp.status_code, resp.headers.get("content-type", ""), resp.text
            retry_after = float(resp.headers.get("retry-after", delay))
            log.warning("anthropic transient error, retrying",
                        extra=log_fields(status=resp.status_code, attempt=attempt + 1))
            await asyncio.sleep(min(retry_after, 20.0))
            delay *= 2
    raise RuntimeError("unreachable")


def _usage(text: str, streamed: bool) -> Usage:
    return parse_sse_usage(text) if streamed else parse_json_usage(json.loads(text))


async def _record(run_id, step_id, purpose, mode, model, requested, key, usage: Usage, latency_ms,
                  fell_back=False, error=None) -> None:  # noqa: ANN001
    # Replayed and scripted calls are costed as if live, so eval reports show real cost per task.
    cost_live = cost_usd(model, usage.input_tokens, usage.output_tokens, usage.cache_read, usage.cache_write)
    cost = cost_live
    if mode == "live":
        SpendLedger(settings.spend_ledger_dir).add(cost_live)
    async with session_scope() as s:
        s.add(ModelCall(run_id=run_id, step_id=step_id, purpose=purpose, mode=mode, model=model,
                        requested_model=requested, cassette_key=key, stop_reason=usage.stop_reason,
                        tokens_in=usage.input_tokens + usage.cache_read + usage.cache_write,
                        tokens_out=usage.output_tokens, cache_read=usage.cache_read,
                        cache_write=usage.cache_write, cost_usd=Decimal(str(round(cost_live, 6))),
                        latency_ms=latency_ms, fell_back=fell_back, error=error))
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
            await emit(s, run_id, "model_call", {"model": model, "mode": mode, "tokens_in": tin,
                                                 "tokens_out": usage.output_tokens, "cost_usd": round(cost, 6),
                                                 "stop_reason": usage.stop_reason, "fell_back": fell_back},
                       step_id=step_id)


@app.post("/v1/messages")
async def messages(request: Request) -> Response:
    started = time.monotonic()
    body: dict[str, Any] = await request.json()
    streamed = bool(body.get("stream"))
    requested = body.get("model", settings.default_agent_model)
    who = await _attribution(request)
    run_id, step_id, purpose, agent = who.run_id, who.step_id, who.purpose, who.agent
    mode = settings.effective_gateway_mode
    key = cassette_key(body)
    try:
        body = clean_request(body)
        await _check_budget(run_id, requested, body)
    except GatewayRefusal as exc:
        return JSONResponse(error_body(exc.kind, exc.message, exc.code, **exc.detail), status_code=exc.status)

    media = "text/event-stream" if streamed else "application/json"
    store = CassetteStore(settings.cassette_dir)

    if mode == "scripted":
        script_key, turns = await _script_for(step_id, agent, run_id)
        index = scripted.assistant_turns(body)
        capture = scripted.capture_enabled(mode, settings.test_capture_prompts)
        if capture and index == 0 and run_id:  # S8: tests assert what reached the prompt; redacted
            async with session_scope() as s:
                await emit(s, run_id, "scripted_prompt", scripted.prompt_capture(body), step_id=step_id)
        turn = scripted.pick_turn(turns, index)
        if turn.get("replay"):
            mode = "replay"  # a test asks for this one request to be answered as in replay mode
    if mode == "scripted":
        if "status" in turn:
            seen = _error_counts.get((script_key, index), 0)
            if seen < int(turn.get("times", 1)):
                _error_counts[(script_key, index)] = seen + 1
                return JSONResponse(error_body("overloaded_error", "scripted transient error"),
                                    status_code=int(turn["status"]))
            turn = scripted.pick_turn(turns, index + 1) if index + 1 < len(turns) else {"text": "Done."}
        message = scripted.render_turn(scripted.resolve_placeholders(turn, body), body, requested)
        text = message_sse(message) if streamed else json.dumps(message)
        await _record(run_id, step_id, purpose, "scripted", requested, requested, key,
                      parse_json_usage(message), int((time.monotonic() - started) * 1000))
        return Response(text, media_type=media)

    if mode == "replay":
        record = store.get(key)
        if record is None:
            msg = f"cassette_miss: no recording for request key {key} (model {requested}); run make eval-record"
            log.error("cassette miss", extra=log_fields(key=key, model=requested))
            async with session_scope() as s:
                await emit(s, run_id, "cassette_miss", {"key": key, "model": requested}, step_id=step_id)
            # ISS-071: a miss answered 409, which the runtime's model client treats as retryable, so one missing
            # Cassette cost 70-100 s of backoff before the Step failed. A 400 is final: the client gives up at once,
            # and the typed `yuno_error` lets the worker fail the Run as cassette_miss without reading the text.
            return JSONResponse(error_body("invalid_request_error", msg, GatewayErrorCode.cassette_miss), status_code=400)
        text = record["response"]
        rec_streamed = record.get("streamed", True)
        if rec_streamed != streamed:  # replay in the shape the client asked for
            message = record.get("message") or {}
            text = message_sse(message) if streamed else json.dumps(message)
        await _record(run_id, step_id, purpose, "replay", record.get("model", requested), requested, key,
                      _usage(record["response"], rec_streamed), int((time.monotonic() - started) * 1000),
                      fell_back=record.get("fell_back", False))
        return Response(text, media_type=media)

    # live
    beta = request.headers.get("anthropic-beta")
    model = requested
    status, ctype, text = await _call_anthropic(body, beta)
    fell_back = False
    if status == 200:
        usage = _usage(text, streamed)
        if usage.stop_reason == "refusal" and model != settings.fallback_model:
            log.warning("refusal, falling back", extra=log_fields(model=model, fallback=settings.fallback_model))
            model, fell_back = settings.fallback_model, True
            status, ctype, text = await _call_anthropic(dict(body, model=model), beta)
    latency = int((time.monotonic() - started) * 1000)
    if status != 200:
        await _record(run_id, step_id, purpose, "live", model, requested, key, Usage(), latency,
                      error=f"http {status}")
        return Response(text, status_code=status, media_type=ctype or "application/json")
    usage = _usage(text, streamed)
    # ISS-050: a streamed call was recorded with message=None, so replaying it to a non-streamed request
    # answered "{}". Root cause: only JSON responses were parsed into a message. The SSE events are now
    # assembled into the same message, so replay can render either shape from any recording.
    message = sse_message(text) if streamed else json.loads(text)
    store.put(key, {"key": key, "model": model, "requested_model": requested, "streamed": streamed,
                    "fell_back": fell_back, "recorded_at": datetime.now(UTC).isoformat(),
                    "response": text, "message": message})
    await _record(run_id, step_id, purpose, "live", model, requested, key, usage, latency, fell_back=fell_back)
    return Response(text, media_type=media)
