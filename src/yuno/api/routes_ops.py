"""Ops: Prometheus metrics and the ops summary, both read from the database when asked.

The worker exposes no port of its own: everything it does (Steps, tool calls, executor, approvals) is in the
database, so the API computes those series at scrape time. Model calls, tokens and cost have one source too: the
`model_calls` rows, served here. The gateway's own /metrics has only what the database doesn't hold (latency,
budget refusals, upstream retries, cassette misses).
"""

import json
from collections.abc import Iterable
from datetime import UTC, datetime

from fastapi import APIRouter, Depends
from fastapi.responses import Response
from prometheus_client import CONTENT_TYPE_LATEST, CollectorRegistry, generate_latest
from prometheus_client.core import CounterMetricFamily, GaugeMetricFamily, HistogramMetricFamily, Metric
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from yuno.api import schemas
from yuno.api.app import db
from yuno.api.health import budget_spend, gateway_ledger_spend, gateway_mode
from yuno.domain.models import RunStatus, TelegramStatus
from yuno.gateway.pricing import PRICES
from yuno.settings import get_settings

router = APIRouter(tags=["ops"])

STEP_BUCKETS = (1, 5, 15, 30, 60, 120, 300, 600, 1800)
ACTIVE = ("queued", "running", "awaiting_approval")
# One row per bucket bound (le, cumulative count), then the +Inf row (NULL, count) carrying the sum of seconds.
_STEP_DURATIONS = """
    WITH d AS (SELECT extract(epoch FROM ended_at - started_at) AS s FROM steps
               WHERE started_at IS NOT NULL AND ended_at IS NOT NULL)
    SELECT b.le, (SELECT count(*) FROM d WHERE d.s <= b.le), NULL FROM unnest(CAST(:buckets AS float8[])) AS b(le)
    UNION ALL SELECT NULL, count(*), coalesce(sum(s), 0) FROM d
    ORDER BY 1 NULLS LAST"""
_COUNTS = """SELECT
    (SELECT count(*) FROM steps s JOIN runs r ON r.id = s.run_id
     WHERE s.status = 'queued' AND r.status IN ('queued', 'running')) AS queue_depth,
    (SELECT count(*) FROM proposed_actions WHERE status = 'pending') AS pending_approvals,
    (SELECT count(*) FROM memories WHERE status = 'pending') AS pending_memories"""
# The whole ops summary in one round trip. The channel Agent is chosen as channels.processor.channel_agent does
# (CHANNEL_AGENT, else the latest Agent listing "telegram"), in SQL so the summary needn't load every Agent.
_SUMMARY = """SELECT
    (SELECT count(*) FROM steps s JOIN runs r ON r.id = s.run_id
     WHERE s.status = 'queued' AND r.status IN ('queued', 'running')) AS queue_depth,
    (SELECT count(*) FROM runs WHERE status = 'queued') AS runs_queued,
    (SELECT count(*) FROM runs WHERE status = 'running') AS runs_running,
    (SELECT count(*) FROM runs WHERE status = 'awaiting_approval') AS runs_awaiting_approval,
    (SELECT count(*) FROM proposed_actions WHERE status = 'pending') AS pending_approvals,
    (SELECT count(*) FROM memories WHERE status = 'pending') AS pending_memories,
    (SELECT coalesce(sum(cost_usd), 0) FROM model_calls WHERE created_at >= :today AND mode = 'live') AS spend,
    (SELECT coalesce(sum(cost_usd), 0) FROM model_calls WHERE created_at >= :today) AS metered,
    (SELECT coalesce(json_agg(t), '[]') FROM (
        SELECT id AS run_id, coalesce(spec->>'name', '?') AS workflow, status, status_reason AS reason, ended_at
        FROM runs WHERE status IN ('limit_exceeded', 'failed') ORDER BY ended_at DESC NULLS LAST LIMIT 5) t)
        AS terminations,
    (SELECT coalesce(json_agg(f), '[]') FROM (
        SELECT id AS schedule_id, name, next_fire_at FROM schedules
        WHERE enabled AND next_fire_at IS NOT NULL ORDER BY next_fire_at LIMIT 5) f) AS next_fires,
    (SELECT data FROM events WHERE type = 'channel_status' AND run_id IS NULL ORDER BY id DESC LIMIT 1)
        AS channel_status,
    (SELECT data->>'host' FROM events WHERE type = 'webhook_registered' AND run_id IS NULL
        ORDER BY id DESC LIMIT 1) AS webhook_host,
    EXISTS (SELECT 1 FROM events WHERE type = 'webhook_registered' AND run_id IS NULL) AS webhook_registered,
    (SELECT av.spec->>'name' FROM agents a
        JOIN agent_versions av ON av.agent_id = a.id AND av.version = a.current_version
        WHERE NOT a.deleted AND CASE WHEN :channel_agent <> '' THEN av.spec->>'name' = :channel_agent
                                     ELSE jsonb_exists(coalesce(av.spec->'channels', '[]'), 'telegram') END
        ORDER BY av.created_at DESC LIMIT 1) AS channel_agent"""


def _json(value: object) -> object:
    return json.loads(value) if isinstance(value, str) else value


def model_label(model: str) -> str:
    """A model name as a metric label: priced models by name, anything else as "other" (bounded cardinality)."""
    return model if model in PRICES else "other"


class _Snapshot:
    """A collector holding the families computed for one scrape."""

    def __init__(self, families: list[Metric]):
        self.families = families

    def collect(self) -> Iterable[Metric]:
        return self.families


async def _rows(session: AsyncSession, sql: str, **params: object) -> list:
    return list((await session.execute(text(sql), params)).all())


@router.get("/metrics", summary="Prometheus metrics (text exposition format)",
            responses={200: {"content": {"text/plain": {}}}})
async def metrics(session: AsyncSession = Depends(db, scope="function")) -> Response:
    runs = CounterMetricFamily("yuno_runs", "Runs that reached a final status", labels=["status"])
    active = GaugeMetricFamily("yuno_runs_active", "Runs not yet finished, by status", labels=["status"])
    counts = dict(await _rows(session, "SELECT status, count(*) FROM runs GROUP BY status"))
    for status in ACTIVE:
        active.add_metric([status], counts.pop(status, 0))
    for status in sorted({s.value for s in RunStatus} - set(ACTIVE) | set(counts)):
        runs.add_metric([status], counts.get(status, 0))

    *le, (_, total, total_seconds) = await _rows(session, _STEP_DURATIONS, buckets=[float(b) for b in STEP_BUCKETS])
    steps = HistogramMetricFamily("yuno_step_duration_seconds", "Step wall time, claim to finish")
    steps.add_metric([], [(f"{b:g}", n) for b, n, _ in le] + [("+Inf", total)], float(total_seconds))

    tools = CounterMetricFamily("yuno_tool_calls", "Tool calls by tool and outcome", labels=["tool", "ok"])
    tool_rows = await _rows(session, "SELECT tool, ok, count(*) FROM tool_calls GROUP BY tool, ok")
    for tool, ok, n in tool_rows or [("none", True, 0)]:
        tools.add_metric([tool, str(ok).lower()], n)

    calls = CounterMetricFamily("yuno_model_calls", "Model calls by mode, model and outcome",
                                labels=["mode", "model", "status"])
    fallbacks = CounterMetricFamily("yuno_model_fallbacks", "Calls answered by the fallback model after a refusal",
                                    labels=["mode"])
    tokens = CounterMetricFamily("yuno_tokens", "Model tokens metered", labels=["mode", "direction"])
    cost = CounterMetricFamily("yuno_cost_usd", "Metered model cost in USD", labels=["mode"])
    by_call: dict[tuple[str, str, str], float] = {}
    by_mode: dict[str, list[float]] = {}
    for mode, model, ok, fell_back, n, tin, tout, usd in await _rows(session, """
            SELECT mode, model, error IS NULL, fell_back, count(*), sum(tokens_in), sum(tokens_out), sum(cost_usd)
            FROM model_calls GROUP BY 1, 2, 3, 4"""):
        key = (mode, model_label(model), "ok" if ok else "error")
        by_call[key] = by_call.get(key, 0) + n
        acc = by_mode.setdefault(mode, [0, 0, 0, 0])
        for i, v in enumerate((n if fell_back else 0, tin or 0, tout or 0, usd or 0)):
            acc[i] += float(v)
    for labels, n in by_call.items():
        calls.add_metric(list(labels), n)
    for mode, (fell, tin, tout, usd) in by_mode.items():
        fallbacks.add_metric([mode], fell)
        tokens.add_metric([mode, "in"], tin)
        tokens.add_metric([mode, "out"], tout)
        cost.add_metric([mode], usd)
    if not by_mode:  # list the series before the first call
        tokens.add_metric(["none", "in"], 0)
        cost.add_metric(["none"], 0)
        calls.add_metric(["none", "none", "ok"], 0)

    [c] = (await session.execute(text(_COUNTS))).mappings().all()
    queue = GaugeMetricFamily("yuno_queue_depth", "Queued Steps of Runs that can still run", value=c["queue_depth"])
    approvals = GaugeMetricFamily("yuno_approvals_pending", "Proposed Actions waiting for a decision",
                                  value=c["pending_approvals"])
    memories = GaugeMetricFamily("yuno_memories_pending", "Proposed memories waiting for review",
                                 value=c["pending_memories"])
    actions = GaugeMetricFamily("yuno_proposed_actions", "Proposed Actions by status", labels=["status"])
    for status, n in await _rows(session, "SELECT status, count(*) FROM proposed_actions GROUP BY status"):
        actions.add_metric([status], n)

    registry = CollectorRegistry(auto_describe=False)
    registry.register(_Snapshot([runs, active, steps, tools, calls, fallbacks, tokens, cost, queue, approvals,
                                 memories, actions]))
    return Response(generate_latest(registry), media_type=CONTENT_TYPE_LATEST)


def _today() -> datetime:
    return datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)


@router.get("/ops/summary")
async def ops_summary(session: AsyncSession = Depends(db, scope="function")) -> schemas.OpsSummary:
    settings = get_settings()
    [r] = (await session.execute(text(_SUMMARY), {"today": _today(), "channel_agent": settings.channel_agent}))\
        .mappings().all()
    reported = _json(r["channel_status"]) or {}
    return schemas.OpsSummary(
        queue_depth=r["queue_depth"], runs_queued=r["runs_queued"], runs_running=r["runs_running"],
        runs_awaiting_approval=r["runs_awaiting_approval"], pending_approvals=r["pending_approvals"],
        pending_memories=r["pending_memories"], metered_today_usd=float(r["metered"]),
        daily_budget_usd=settings.daily_budget_usd, model_mode=await gateway_mode(),
        spend_today_usd=budget_spend(float(r["spend"]), gateway_ledger_spend()),
        recent_terminations=[schemas.Termination.model_validate(t) for t in _json(r["terminations"])],
        next_schedules=[schemas.NextFire.model_validate(f) for f in _json(r["next_fires"])],
        telegram=TelegramStatus(configured=bool(reported.get("telegram_configured")),
                                allowlist_size=int(reported.get("allowlist_size", 0)),
                                webhook_registered=r["webhook_registered"], webhook_host=r["webhook_host"],
                                agent=r["channel_agent"]),
        jaeger_url=settings.jaeger_ui_url.rstrip("/") or None, generated_at=datetime.now(UTC))
