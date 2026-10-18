"""Eval results (S13, story 96): the stored eval runs and each run's per-case scores, read-only.

The eval runner writes eval_runs for model results (live or replay); scripted smoke runs are never stored.
"""

import uuid
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from yuno.api import schemas
from yuno.api.app import db
from yuno.db.models import EvalRun

router = APIRouter(prefix="/evals", tags=["evals"])


def _summary(row: EvalRun) -> dict[str, Any]:
    s: dict[str, Any] = row.summary or {}
    test, agree = s.get("test_split") or {}, s.get("judge_agreement") or {}
    return dict(id=row.id, label=row.label, split=row.split, mode=row.mode, dataset_version=s.get("dataset_version"),
                prompts=s.get("prompts"), model_override=s.get("model_override"), models=s.get("models", []),
                cases=s.get("cases", len(row.results or [])),
                deterministic_pass_rate=s.get("deterministic_pass_rate", 0.0), e2e_success=s.get("e2e_success", 0.0),
                test_deterministic_pass_rate=test.get("deterministic_pass_rate") if test.get("cases") else None,
                test_e2e_success=test.get("e2e_success") if test.get("cases") else None,
                cost_per_completed_task_usd=s.get("cost_per_completed_task_usd"),
                total_cost_usd=s.get("total_cost_usd", 0.0), rubric_mean=s.get("rubric_mean"),
                judge_agreement_exact=agree.get("exact"), judge_agreement_within_one=agree.get("within_one"),
                cassette_misses=s.get("cassette_misses", 0), created_at=row.created_at)


def _case(c: dict[str, Any]) -> schemas.EvalCaseResultOut:
    judge = c.get("judge") or {}
    return schemas.EvalCaseResultOut(
        id=c["id"], split=c.get("split", ""), category=c.get("category", ""), status=c.get("status", ""),
        run_id=c.get("run_id"), cost_usd=c.get("cost_usd", 0.0), tokens=c.get("tokens", 0),
        wall_seconds=c.get("wall_seconds"), evaluators=[schemas.EvalScoreOut(**e) for e in c.get("evaluators", [])],
        judge_scores=judge.get("scores") or {}, judge_error=judge.get("error"))


@router.get("", summary="Stored eval runs, newest first")
async def list_eval_runs(session: AsyncSession = Depends(db, scope="function")) -> list[schemas.EvalRunSummaryOut]:
    rows = (await session.execute(select(EvalRun).order_by(desc(EvalRun.created_at)).limit(200))).scalars().all()
    return [schemas.EvalRunSummaryOut(**_summary(r)) for r in rows]


@router.get("/{eval_run_id}", summary="One eval run with its per-case, per-evaluator scores")
async def get_eval_run(eval_run_id: uuid.UUID, session: AsyncSession = Depends(db, scope="function")) -> schemas.EvalRunOut:
    row = await session.get(EvalRun, eval_run_id)
    if row is None:
        raise HTTPException(404, "unknown eval run")
    rates = (row.summary or {}).get("evaluators", {})
    # JSONB keeps no key order, so the evaluators come back in the order the cases list them.
    order = [e["name"] for c in (row.results or [])[:1] for e in c.get("evaluators", [])]
    ordered = {n: rates[n] for n in order if n in rates} | rates
    return schemas.EvalRunOut(**_summary(row), evaluators=ordered, results=[_case(c) for c in row.results or []])
