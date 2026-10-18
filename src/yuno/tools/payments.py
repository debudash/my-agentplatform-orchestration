"""Fixed, parameterised queries over the payments schema, run with the read-only role."""

import hashlib
import json
import math
from datetime import timedelta
from typing import Any, Literal

from sqlalchemy import text

from yuno.db.session import session_scope
from yuno.settings import get_settings

GroupBy = Literal["provider", "merchant", "decline_code"]
_GROUP_COLUMNS = {"provider": "provider", "merchant": "merchant", "decline_code": "coalesce(decline_code, '-')"}
ROW_LIMIT = 50


def evidence_id(prefix: str, payload: Any) -> str:
    digest = hashlib.sha256(json.dumps(payload, sort_keys=True, default=str).encode()).hexdigest()
    return f"{prefix}-{digest[:8]}"


async def data_clock(session) -> Any:  # noqa: ANN001
    return (await session.execute(text("SELECT max(created_at) FROM payments.transactions"))).scalar()


async def query_declines(window_minutes: int, group_by: GroupBy, provider: str | None, merchant: str | None,
                         baseline_days: int) -> dict[str, Any]:
    column = _GROUP_COLUMNS[group_by]  # chosen from a fixed map, never from model text
    async with session_scope(get_settings().readonly_database_url) as s:
        as_of = await data_clock(s)
        if as_of is None:
            return {"as_of": None, "rows": [], "memos": []}
        start = as_of - timedelta(minutes=window_minutes)
        base_start = start - timedelta(days=baseline_days)
        params = {"start": start, "end": as_of, "base_start": base_start, "provider": provider,
                  "merchant": merchant, "limit": ROW_LIMIT}
        filters = ("(CAST(:provider AS text) IS NULL OR provider = :provider) "
                   "AND (CAST(:merchant AS text) IS NULL OR merchant = :merchant)")
        sql = text(f"""
            WITH w AS (
              SELECT {column} AS grp, count(*) AS total,
                     count(*) FILTER (WHERE status = 'declined') AS declined
              FROM payments.transactions
              WHERE created_at > :start AND created_at <= :end AND {filters}
              GROUP BY 1),
            b AS (
              SELECT {column} AS grp, count(*) AS total,
                     count(*) FILTER (WHERE status = 'declined') AS declined
              FROM payments.transactions
              WHERE created_at > :base_start AND created_at <= :start AND {filters}
              GROUP BY 1)
            SELECT w.grp, w.total, w.declined, b.total AS b_total, b.declined AS b_declined
            FROM w LEFT JOIN b ON b.grp = w.grp
            ORDER BY w.declined DESC, w.grp LIMIT :limit""")  # noqa: S608 - column comes from a fixed map
        rows = []
        for r in (await s.execute(sql, params)).mappings():
            rate = r["declined"] / r["total"] if r["total"] else 0.0
            b_rate = (r["b_declined"] / r["b_total"]) if r["b_total"] else None
            rows.append({"group": r["grp"], "total": r["total"], "declined": r["declined"],
                         "decline_rate": round(rate, 4),
                         "baseline_rate": round(b_rate, 4) if b_rate is not None else None,
                         "baseline_total": r["b_total"] or 0})
        memos = (await s.execute(text(f"""
            SELECT id, merchant, provider, memo FROM payments.transactions
            WHERE created_at > :start AND created_at <= :end AND {filters}
              AND status = 'declined' AND memo IS NOT NULL
            ORDER BY id LIMIT 5"""), params)).mappings().all()  # noqa: S608
        return {"as_of": as_of.isoformat(), "window_minutes": window_minutes, "group_by": group_by,
                "baseline_days": baseline_days, "rows": rows,
                "memos": [dict(m) for m in memos]}


def compute_stats(observed_declined: int, observed_total: int, baseline_rate: float) -> dict[str, Any]:
    if observed_total <= 0:
        return {"rate": None, "z_score": None, "significant": False, "note": "no observations"}
    rate = observed_declined / observed_total
    p = min(max(baseline_rate, 1e-4), 1 - 1e-4)
    se = math.sqrt(p * (1 - p) / observed_total)
    z = (rate - p) / se
    return {"rate": round(rate, 4), "baseline_rate": round(baseline_rate, 4),
            "absolute_change": round(rate - baseline_rate, 4),
            "relative_change": round((rate - baseline_rate) / p, 3), "z_score": round(z, 2),
            "significant": abs(z) >= 3.0}
