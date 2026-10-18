"""MCP server exposing the platform tools to the agent runtime over streamable HTTP.

Every tool runs through `_run`: resolve the Step from the X-Yuno-Step header, admit (allowlist, deny list,
tool-call limit), execute with a timeout and transient-error retries, return a typed ToolResult, and
record the call as evidence in the Decision Trace.
"""

import asyncio
import json
import time
from collections.abc import Awaitable, Callable
from typing import Any

from mcp.server.mcpserver import Context, MCPServer
from pydantic import ValidationError
from sqlalchemy import select
from starlette.requests import Request
from starlette.responses import JSONResponse

from yuno.db.events import emit
from yuno.db.models import Handoff
from yuno.db.session import session_scope
from yuno.domain.models import RoutingChange, ToolErrorCode, ToolResult
from yuno.executor import proposals
from yuno.observability.logging import get_logger, log_fields, step_id_var
from yuno.settings import get_settings
from yuno.tools import guardrails, payments
from yuno.tools.context import StepContext, ToolDenied, admit, error, load_step_context, record
from yuno.tools.untrusted import UNTRUSTED_NOTE, wrap

log = get_logger("yuno.tools")
mcp = MCPServer(name="yuno", instructions="Yuno platform tools. " + UNTRUSTED_NOTE)

TIMEOUTS = {"query_declines": 5.0, "compute_stats": 2.0, "submit_handoff": 5.0, "propose_routing_change": 5.0}
RETRYABLE = (TimeoutError, ConnectionError, OSError)


def _step_header(ctx: Context) -> str | None:
    headers = ctx.headers or {}
    return headers.get("x-yuno-step") or headers.get("X-Yuno-Step")


async def _run(ctx: Context, tool: str, args: dict[str, Any],
               body: Callable[[StepContext], Awaitable[ToolResult]], read_only: bool = True) -> str:
    started = time.monotonic()
    step_ctx: StepContext | None = None
    attempts = 0
    try:
        step_ctx = await load_step_context(_step_header(ctx))
        step_id_var.set(str(step_ctx.step_id))
        await admit(step_ctx, tool)
        delay = 0.2
        while True:
            attempts += 1
            try:
                result = await asyncio.wait_for(body(step_ctx), timeout=TIMEOUTS.get(tool, 10.0))
                break
            except RETRYABLE as exc:  # transient: retry read-only tools with backoff
                if not read_only or attempts >= 3:
                    code = ToolErrorCode.TIMEOUT if isinstance(exc, TimeoutError) else ToolErrorCode.UPSTREAM_ERROR
                    result = error(code, f"{tool} failed after {attempts} attempts", retryable=True)
                    break
                await asyncio.sleep(delay)
                delay *= 2
    except ToolDenied as denied:
        result = error(denied.code, denied.message)
    except ValidationError as exc:
        result = error(ToolErrorCode.INVALID_ARGS, exc.errors(include_url=False).__repr__()[:800])
    except Exception as exc:  # noqa: BLE001 - typed error back to the agent, details in the log
        log.exception("tool failed", extra=log_fields(tool=tool))
        result = error(ToolErrorCode.UPSTREAM_ERROR, f"{tool} failed: {type(exc).__name__}")
    await record(step_ctx, tool, args, result, started, attempts or 1)
    return result.model_dump_json(exclude_none=True)


@mcp.tool(description="Decline counts and rates over a recent window, grouped by provider, merchant or "
                      "decline_code, with a baseline from the preceding days. Returns an evidence_id (query ID) "
                      "to cite. Sample memos are returned as untrusted_text.")
async def query_declines(ctx: Context, window_minutes: int = 60, group_by: str = "provider",
                         provider: str | None = None, merchant: str | None = None,
                         baseline_days: int = 7) -> str:
    args = {"window_minutes": window_minutes, "group_by": group_by, "provider": provider,
            "merchant": merchant, "baseline_days": baseline_days}

    async def body(_: StepContext) -> ToolResult:
        if group_by not in payments._GROUP_COLUMNS:
            return error(ToolErrorCode.INVALID_ARGS, "group_by must be provider, merchant or decline_code")
        if not 5 <= window_minutes <= 10080 or not 0 <= baseline_days <= 30:
            return error(ToolErrorCode.INVALID_ARGS, "window_minutes 5..10080, baseline_days 0..30")
        data = await payments.query_declines(window_minutes, group_by, provider, merchant, baseline_days)  # type: ignore[arg-type]
        memos = data.pop("memos")
        eid = payments.evidence_id("q", {"args": args, "rows": data["rows"], "as_of": data["as_of"]})
        untrusted = [wrap(f"transaction:{m['id']}:memo", m["memo"]) for m in memos]
        return ToolResult(ok=True, data=data, evidence_id=eid, untrusted_text=untrusted)

    return await _run(ctx, "query_declines", args, body)


@mcp.tool(description="Statistics for an observed decline rate against a baseline: rate change and z-score "
                      "(significant when |z| >= 3). Use this instead of doing arithmetic yourself.")
async def compute_stats(ctx: Context, observed_declined: int, observed_total: int, baseline_rate: float) -> str:
    args = {"observed_declined": observed_declined, "observed_total": observed_total,
            "baseline_rate": baseline_rate}

    async def body(_: StepContext) -> ToolResult:
        if observed_declined < 0 or observed_total < 0 or not 0 <= baseline_rate <= 1:
            return error(ToolErrorCode.INVALID_ARGS, "counts must be >= 0 and baseline_rate in 0..1")
        data = payments.compute_stats(observed_declined, observed_total, baseline_rate)
        return ToolResult(ok=True, data=data, evidence_id=payments.evidence_id("c", {"args": args}))

    return await _run(ctx, "compute_stats", args, body)


@mcp.tool(description="Finish your Step by submitting your result. `payload` must match the output contract "
                      "in your instructions exactly, including evidence_ids you cite. If it is rejected, fix the "
                      "listed problems and call this again. After it is accepted, stop.")
async def submit_handoff(ctx: Context, payload: dict[str, Any]) -> str:
    async def body(step: StepContext) -> ToolResult:
        model = step.agent.output_contract.pydantic_model()
        try:
            valid = model.model_validate(payload).model_dump(mode="json")
        except ValidationError as exc:
            problems = [{"field": ".".join(map(str, e["loc"])), "problem": e["msg"]} for e in exc.errors()]
            async with session_scope() as s:
                await emit(s, step.run_id, "handoff_rejected", {"problems": problems}, step_id=step.step_id)
            return error(ToolErrorCode.INVALID_ARGS, "Handoff does not match the output contract: "
                         + json.dumps(problems)[:900])
        async with session_scope() as s:
            existing = (await s.execute(select(Handoff).where(Handoff.step_id == step.step_id))).scalar_one_or_none()
            if existing:
                return ToolResult(ok=True, data={"accepted": True, "note": "already submitted; stop now"})
            s.add(Handoff(run_id=step.run_id, step_id=step.step_id, node_id=step.node_id, agent=step.agent.name,
                          contract=step.agent.output_contract.name, payload=valid))
            await emit(s, step.run_id, "handoff", {"agent": step.agent.name, "contract":
                                                   step.agent.output_contract.name, "payload": valid},
                       step_id=step.step_id)
        return ToolResult(ok=True, data={"accepted": True, "note": "Handoff accepted. Your Step is complete; stop."})

    return await _run(ctx, "submit_handoff", {"payload": payload}, body, read_only=False)


@mcp.tool(description="Propose moving `pct` percentage points (at most 50) of a Merchant's traffic from one "
                      "Provider to another. This does NOT change routing: it records a Proposed Action that a "
                      "human approver decides on. Cite the evidence_ids from this Run's tool calls that justify it. "
                      "Returns proposed_action_id.")
async def propose_routing_change(ctx: Context, merchant: str, from_provider: str, to_provider: str, pct: float,
                                 reason: str, evidence_ids: list[str]) -> str:
    args = {"merchant": merchant, "from_provider": from_provider, "to_provider": to_provider, "pct": pct,
            "reason": reason, "evidence_ids": evidence_ids}

    async def body(step: StepContext) -> ToolResult:
        settings = get_settings()
        change = RoutingChange(merchant=merchant, from_provider=from_provider, to_provider=to_provider, pct=pct,
                               reason=reason)
        refusal = guardrails.routing_guardrail(
            change, await guardrails.run_merchants(step.run_id), max_pct=settings.max_route_shift_pct,
            blocked=settings.blocked_provider_set, max_merchants=settings.max_merchants_per_run)
        if refusal is None and not evidence_ids:
            refusal = "cite at least one evidence_id from this Run's tool calls"
        if refusal is None:
            unknown = [e for e in evidence_ids if e not in await guardrails.grounded_evidence(step.run_id, evidence_ids)]
            if unknown:
                refusal = f"evidence {unknown} did not come from a successful tool call in this Run"
        if refusal is not None:
            async with session_scope() as s:
                await emit(s, step.run_id, "guardrail_blocked", {"tool": "propose_routing_change", "args": args,
                                                                 "reason": refusal}, step_id=step.step_id)
            return error(ToolErrorCode.BLOCKED_BY_GUARDRAIL, refusal)
        action = await proposals.propose(step.run_id, step.step_id, "propose_routing_change", change, evidence_ids)
        return ToolResult(ok=True, data={"status": "pending_approval", "proposed_action_id": str(action.id)})

    return await _run(ctx, "propose_routing_change", args, body, read_only=False)


@mcp.custom_route("/healthz", methods=["GET"])
async def healthz(_: Request) -> JSONResponse:
    return JSONResponse({"status": "ok"})


def create_app():  # noqa: ANN201
    return mcp.streamable_http_app(stateless_http=True, json_response=True, host="0.0.0.0")  # noqa: S104
