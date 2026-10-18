"""Schedules: create, list, edit, enable/disable, fire now. The scheduler tick in the worker fires them."""

import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from yuno.api import schemas
from yuno.api.app import db
from yuno.api.identity import current_principal, require
from yuno.db.models import Agent, Run, Schedule, Workflow
from yuno.domain.models import Principal, Role, ScheduleSpec
from yuno.orchestrator import engine
from yuno.scheduler.firing import fire_now
from yuno.scheduler.timing import ScheduleExprError, describe, next_fire, resolve_once

router = APIRouter(prefix="/schedules", tags=["schedules"])


async def _target_name(session: AsyncSession, kind: str, target_id: uuid.UUID) -> str | None:
    target = await session.get(Agent if kind == "agent" else Workflow, target_id)
    return None if target is None or target.deleted else target.name


def _first_fire(kind: str, expr: str, tz: str) -> datetime:
    """The next fire time counted from now; 422 if the expression doesn't parse or has nothing left to fire."""
    try:
        nxt = next_fire(kind, expr, tz, engine.now().replace(microsecond=0))
    except ScheduleExprError as exc:
        raise HTTPException(422, str(exc)) from exc
    if nxt is None:
        raise HTTPException(422, "the one-off time is in the past")
    return nxt


async def _apply(session: AsyncSession, schedule: Schedule, spec: ScheduleSpec) -> None:
    if await _target_name(session, spec.target_kind, spec.target_id) is None:
        raise HTTPException(422, f"unknown {spec.target_kind.capitalize()} {spec.target_id}")
    expr = spec.expr.strip()
    if spec.kind == "once":
        try:
            expr = resolve_once(expr, spec.timezone, engine.now().replace(microsecond=0))
        except ScheduleExprError as exc:
            raise HTTPException(422, str(exc)) from exc
    timing_unchanged = (schedule.kind, schedule.expr, schedule.timezone) == (spec.kind, expr, spec.timezone)
    re_enabled = spec.enabled and schedule.enabled is False
    # An edit that leaves the timing alone keeps its Fire Time; otherwise count from now.
    next_fire_at = schedule.next_fire_at if timing_unchanged and not re_enabled         else _first_fire(spec.kind, expr, spec.timezone)
    for field, value in spec.model_dump(exclude={"expr"}).items():
        setattr(schedule, field, value)
    schedule.expr = expr
    schedule.next_fire_at = next_fire_at


def _description(s: Schedule) -> str:
    try:
        return describe(s.kind, s.expr, s.timezone, engine.now())
    except ScheduleExprError as exc:  # a bad stored row must not break the list
        return f"invalid: {exc}"


async def _out(session: AsyncSession, s: Schedule) -> schemas.ScheduleOut:
    return schemas.ScheduleOut(
        id=s.id, name=s.name, kind=s.kind, expr=s.expr, timezone=s.timezone, target_kind=s.target_kind,
        target_id=s.target_id, target_name=await _target_name(session, s.target_kind, s.target_id), input=s.input,
        catch_up=s.catch_up, enabled=s.enabled, system=s.system, created_by=s.created_by, description=_description(s),
        next_fire_at=s.next_fire_at, last_fired_at=s.last_fired_at, created_at=s.created_at)


async def _get(session: AsyncSession, schedule_id: uuid.UUID, lock: bool = False) -> Schedule:
    schedule = await session.get(Schedule, schedule_id, with_for_update=lock)
    if schedule is None:
        raise HTTPException(404, "unknown Schedule")
    return schedule


@router.get("")
async def list_schedules(session: AsyncSession = Depends(db, scope="function")) -> list[schemas.ScheduleOut]:
    rows = (await session.execute(select(Schedule).order_by(Schedule.name))).scalars().all()
    return [await _out(session, s) for s in rows]


@router.post("", status_code=201)
async def create_schedule(spec: ScheduleSpec, session: AsyncSession = Depends(db, scope="function"),
                          principal: Principal = Depends(current_principal)) -> schemas.ScheduleOut:
    require(principal, Role.operator)
    schedule = Schedule(created_by=principal.user)
    await _apply(session, schedule, spec)
    session.add(schedule)
    await session.flush()
    await session.refresh(schedule)
    return await _out(session, schedule)


@router.get("/{schedule_id}")
async def get_schedule(schedule_id: uuid.UUID, session: AsyncSession = Depends(db, scope="function")) -> schemas.ScheduleOut:
    return await _out(session, await _get(session, schedule_id))


@router.put("/{schedule_id}")
async def update_schedule(schedule_id: uuid.UUID, spec: ScheduleSpec, session: AsyncSession = Depends(db, scope="function"),
                          principal: Principal = Depends(current_principal)) -> schemas.ScheduleOut:
    require(principal, Role.operator)
    schedule = await _get(session, schedule_id, lock=True)
    await _apply(session, schedule, spec)
    return await _out(session, schedule)


@router.delete("/{schedule_id}", status_code=204)
async def delete_schedule(schedule_id: uuid.UUID, session: AsyncSession = Depends(db, scope="function"),
                          principal: Principal = Depends(current_principal)) -> None:
    require(principal, Role.operator)
    schedule = await _get(session, schedule_id, lock=True)
    if schedule.system:
        raise HTTPException(409, "system schedules can be disabled but not deleted")
    # Past Runs keep the schedule in trigger.ref; the foreign key is released so the row can go.
    await session.execute(update(Run).where(Run.schedule_id == schedule_id).values(schedule_id=None))
    await session.delete(schedule)


@router.post("/{schedule_id}/enable")
async def enable_schedule(schedule_id: uuid.UUID, session: AsyncSession = Depends(db, scope="function"),
                          principal: Principal = Depends(current_principal)) -> schemas.ScheduleOut:
    require(principal, Role.operator)
    schedule = await _get(session, schedule_id, lock=True)
    if not schedule.enabled:  # count from now: time spent disabled is not downtime to catch up
        schedule.next_fire_at = _first_fire(schedule.kind, schedule.expr, schedule.timezone)
        schedule.enabled = True
    return await _out(session, schedule)


@router.post("/{schedule_id}/disable")
async def disable_schedule(schedule_id: uuid.UUID, session: AsyncSession = Depends(db, scope="function"),
                           principal: Principal = Depends(current_principal)) -> schemas.ScheduleOut:
    require(principal, Role.operator)
    schedule = await _get(session, schedule_id, lock=True)
    schedule.enabled = False
    return await _out(session, schedule)


@router.post("/{schedule_id}/fire-now", status_code=201)
async def fire_schedule_now(schedule_id: uuid.UUID, session: AsyncSession = Depends(db, scope="function"),
                            principal: Principal = Depends(current_principal)) -> schemas.RunCreated:
    require(principal, Role.operator)
    run = await fire_now(session, await _get(session, schedule_id, lock=True), principal.user)
    if run is None:
        raise HTTPException(422, "the schedule's target can no longer be run")
    return schemas.RunCreated(id=run.id, status=run.status)
