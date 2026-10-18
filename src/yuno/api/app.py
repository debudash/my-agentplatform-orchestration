"""The platform HTTP API: REST + SSE, documented by its OpenAPI contract."""

import asyncio
import json
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import ValidationError
from sqlalchemy import desc, func, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession
from sse_starlette.sse import EventSourceResponse

from yuno import catalog
from yuno.api import schemas
from yuno.api.health import gateway_mode
from yuno.api.identity import current_principal, require
from yuno.api.sse import broker
from yuno.db.models import (
    Agent,
    AgentVersion,
    Event,
    Handoff,
    ProposedAction,
    Run,
    Step,
    ToolCall,
    Workflow,
    WorkflowVersion,
)
from yuno.db.session import get_sessionmaker
from yuno.domain.models import BUILTIN_CONTRACTS, AgentSpec, Principal, Role, StartRun, Trigger, WorkflowSpec
from yuno.observability.logging import setup_logging
from yuno.orchestrator import engine
from yuno.orchestrator.validation import OPERATORS_BY_TYPE, validate_workflow

ROUTERS: list = []


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    setup_logging("api")
    await broker.start()
    yield
    await broker.stop()


app = FastAPI(title="Yuno Agent Platform API", version="0.1.0", lifespan=lifespan,
              description="Configure Agents and Workflows, run them, watch them live, and approve side effects.")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])


# ISS-003: a 201 or 204 reached the client before its transaction committed, so the next request
# could miss the write (POST /schedules saw "unknown Agent" right after POST /agents). FastAPI ends
# yield dependencies after the response by default; every route takes this one with scope="function",
# so the commit (or its failure) happens before anything is sent.
async def db() -> AsyncIterator[AsyncSession]:
    async with get_sessionmaker()() as session:
        try:
            yield session
            await session.commit()
        except BaseException:
            await session.rollback()
            raise


@app.exception_handler(catalog.CatalogError)
async def _catalog_error(_: Request, exc: catalog.CatalogError) -> JSONResponse:
    return JSONResponse({"detail": str(exc), "problems": [p.__dict__ for p in exc.problems]}, status_code=exc.status)


@app.exception_handler(engine.RunRejected)
async def _run_rejected(_: Request, exc: engine.RunRejected) -> JSONResponse:
    return JSONResponse({"detail": str(exc)}, status_code=400)


# ---------------------------------------------------------------- health

@app.get("/healthz", tags=["ops"])
async def healthz() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/readyz", tags=["ops"], responses={503: {"model": schemas.ReadyOut}})
async def readyz(session: AsyncSession = Depends(db, scope="function")) -> schemas.ReadyOut:
    """Ready when the database answers and the model gateway is reachable (Runs cannot progress without it)."""
    await session.execute(text("SELECT 1"))
    mode = await gateway_mode()
    reachable = mode != "unreachable"
    ready = schemas.ReadyOut(status="ready" if reachable else "not_ready", model_mode=mode,
                             checks={"database": "ok", "gateway": "ok" if reachable else "unreachable"})
    return ready if reachable else JSONResponse(ready.model_dump(), status_code=503)  # type: ignore[return-value]


@app.get("/me", tags=["identity"])
async def me(principal: Principal = Depends(current_principal)) -> Principal:
    return principal


# ---------------------------------------------------------------- agents

async def _agent_out(session: AsyncSession, agent: Agent) -> schemas.AgentOut:
    v = (await session.execute(select(AgentVersion).where(
        AgentVersion.agent_id == agent.id, AgentVersion.version == agent.current_version))).scalar_one()
    return schemas.AgentOut(id=agent.id, name=agent.name, version=v.version, version_id=v.id,
                            spec=AgentSpec.model_validate(v.spec), updated_at=v.created_at)


@app.get("/agents", tags=["agents"])
async def list_agents(session: AsyncSession = Depends(db, scope="function")) -> list[schemas.AgentOut]:
    agents = (await session.execute(select(Agent).where(Agent.deleted.is_(False)).order_by(Agent.name))).scalars()
    return [await _agent_out(session, a) for a in agents]


@app.post("/agents", tags=["agents"], status_code=201)
async def create_agent(spec: AgentSpec, session: AsyncSession = Depends(db, scope="function"),
                       principal: Principal = Depends(current_principal)) -> schemas.AgentOut:
    require(principal, Role.operator)
    return await _agent_out(session, await catalog.save_agent(session, spec, principal.user))


@app.get("/agents/{agent_id}", tags=["agents"])
async def get_agent(agent_id: uuid.UUID, session: AsyncSession = Depends(db, scope="function")) -> schemas.AgentOut:
    agent = await session.get(Agent, agent_id)
    if agent is None or agent.deleted:
        raise HTTPException(404, "unknown Agent")
    return await _agent_out(session, agent)


@app.put("/agents/{agent_id}", tags=["agents"])
async def update_agent(agent_id: uuid.UUID, spec: AgentSpec, session: AsyncSession = Depends(db, scope="function"),
                       principal: Principal = Depends(current_principal)) -> schemas.AgentOut:
    require(principal, Role.operator)
    return await _agent_out(session, await catalog.save_agent(session, spec, principal.user, agent_id))


@app.delete("/agents/{agent_id}", tags=["agents"], status_code=204)
async def delete_agent(agent_id: uuid.UUID, session: AsyncSession = Depends(db, scope="function"),
                       principal: Principal = Depends(current_principal)) -> None:
    require(principal, Role.operator)
    await catalog.delete_agent(session, agent_id)


@app.get("/agents/{agent_id}/versions", tags=["agents"])
async def agent_versions(agent_id: uuid.UUID,
                         session: AsyncSession = Depends(db, scope="function")) -> list[schemas.AgentVersionOut]:
    if await session.get(Agent, agent_id) is None:
        raise HTTPException(404, "unknown Agent")
    rows = (await session.execute(select(AgentVersion).where(AgentVersion.agent_id == agent_id)
                                  .order_by(desc(AgentVersion.version)))).scalars()
    # ISS-091: every stored spec was validated as today's AgentSpec, so one old version that no longer fits
    # (a renamed or retired field) made the whole history a 500. History is a record, not configuration:
    # each version is returned as stored, with `valid` saying whether it still validates.
    out = []
    for v in rows:
        try:
            spec, valid = AgentSpec.model_validate(v.spec).model_dump(mode="json"), True
        except ValidationError:
            spec, valid = v.spec, False
        out.append(schemas.AgentVersionOut(id=v.id, version=v.version, created_by=v.created_by,
                                           created_at=v.created_at, spec=spec, valid=valid))
    return out


# ---------------------------------------------------------------- workflows

async def _workflow_out(session: AsyncSession, wf: Workflow) -> schemas.WorkflowOut:
    v = (await session.execute(select(WorkflowVersion).where(
        WorkflowVersion.workflow_id == wf.id, WorkflowVersion.version == wf.current_version))).scalar_one()
    return schemas.WorkflowOut(id=wf.id, name=wf.name, version=v.version, version_id=v.id, template=wf.template,
                               spec=WorkflowSpec.model_validate(v.spec), updated_at=v.created_at)


@app.get("/workflows", tags=["workflows"])
async def list_workflows(session: AsyncSession = Depends(db, scope="function")) -> list[schemas.WorkflowOut]:
    rows = (await session.execute(select(Workflow).where(Workflow.deleted.is_(False))
                                  .order_by(Workflow.name))).scalars()
    return [await _workflow_out(session, w) for w in rows]


@app.get("/contracts", tags=["workflows"], summary="Built-in Output Contracts and the condition operators per field type")
async def list_contracts() -> schemas.ContractsOut:
    return schemas.ContractsOut(contracts=list(BUILTIN_CONTRACTS.values()), operators_by_type=OPERATORS_BY_TYPE)


@app.post("/workflows/validate", tags=["workflows"])
async def validate(spec: WorkflowSpec, session: AsyncSession = Depends(db, scope="function")) -> list[schemas.ValidationProblem]:
    problems = validate_workflow(spec, await catalog.agent_specs(session))
    return [schemas.ValidationProblem(element=p.element, message=p.message) for p in problems]


@app.post("/workflows", tags=["workflows"], status_code=201)
async def create_workflow(spec: WorkflowSpec, session: AsyncSession = Depends(db, scope="function"),
                          principal: Principal = Depends(current_principal)) -> schemas.WorkflowOut:
    require(principal, Role.operator)
    return await _workflow_out(session, await catalog.save_workflow(session, spec, principal.user))


@app.get("/workflows/{workflow_id}", tags=["workflows"])
async def get_workflow(workflow_id: uuid.UUID, session: AsyncSession = Depends(db, scope="function")) -> schemas.WorkflowOut:
    wf = await session.get(Workflow, workflow_id)
    if wf is None or wf.deleted:
        raise HTTPException(404, "unknown Workflow")
    return await _workflow_out(session, wf)


@app.put("/workflows/{workflow_id}", tags=["workflows"])
async def update_workflow(workflow_id: uuid.UUID, spec: WorkflowSpec, session: AsyncSession = Depends(db, scope="function"),
                          principal: Principal = Depends(current_principal)) -> schemas.WorkflowOut:
    require(principal, Role.operator)
    return await _workflow_out(session, await catalog.save_workflow(session, spec, principal.user, workflow_id))


@app.get("/workflows/{workflow_id}/versions", tags=["workflows"])
async def workflow_versions(workflow_id: uuid.UUID,
                            session: AsyncSession = Depends(db, scope="function")) -> list[schemas.WorkflowVersionOut]:
    if await session.get(Workflow, workflow_id) is None:
        raise HTTPException(404, "unknown Workflow")
    rows = (await session.execute(select(WorkflowVersion).where(WorkflowVersion.workflow_id == workflow_id)
                                  .order_by(desc(WorkflowVersion.version)))).scalars()
    return [schemas.WorkflowVersionOut(id=v.id, version=v.version, created_by=v.created_by, created_at=v.created_at,
                                       spec=WorkflowSpec.model_validate(v.spec)) for v in rows]


@app.delete("/workflows/{workflow_id}", tags=["workflows"], status_code=204)
async def delete_workflow(workflow_id: uuid.UUID, session: AsyncSession = Depends(db, scope="function"),
                          principal: Principal = Depends(current_principal)) -> None:
    require(principal, Role.operator)
    wf = await session.get(Workflow, workflow_id)
    if wf is None or wf.deleted:
        raise HTTPException(404, "unknown Workflow")
    wf.deleted = True


# ---------------------------------------------------------------- runs

_SUMMARY_COLUMNS = (
    Run.id, func.coalesce(Run.spec["name"].astext, "?").label("workflow"), Run.status, Run.status_reason,
    Run.triggered_by, func.coalesce(Run.trigger["kind"].astext, "manual").label("trigger_kind"), Run.step_count,
    Run.tokens_in, Run.tokens_out, Run.cost_usd, Run.trace_id, Run.created_at, Run.ended_at, Run.agent_versions)


def _summary(run: Run) -> schemas.RunSummary:
    return schemas.RunSummary(id=run.id, workflow=run.spec.get("name", "?"), status=run.status,
                              status_reason=run.status_reason, triggered_by=run.triggered_by,
                              trigger_kind=run.trigger.get("kind", "manual"), step_count=run.step_count,
                              tokens_in=run.tokens_in, tokens_out=run.tokens_out, cost_usd=float(run.cost_usd),
                              trace_id=run.trace_id, created_at=run.created_at, ended_at=run.ended_at,
                              agent_versions=run.agent_versions)


@app.post("/runs", tags=["runs"], status_code=201)
async def start_run(body: StartRun, session: AsyncSession = Depends(db, scope="function"),
                    principal: Principal = Depends(current_principal)) -> schemas.RunCreated:
    require(principal, Role.operator)
    run = await engine.create_run(session, workflow_id=body.workflow_id, agent_id=body.agent_id,
                                  run_input=body.input, trigger=Trigger(kind="manual", by=principal.user),
                                  limits=body.limits)
    return schemas.RunCreated(id=run.id, status=run.status)


@app.get("/runs", tags=["runs"])
async def list_runs(status: str | None = None, workflow: str | None = None, trigger: str | None = None,
                    agent_id: uuid.UUID | None = Query(None, description="Only Runs that pinned a version of this Agent"),
                    limit: int = Query(50, le=200), session: AsyncSession = Depends(db, scope="function")) -> list[schemas.RunSummary]:
    # S12: only the summary's columns; the Run State and Workflow spec are large and not needed for a list.
    q = select(*_SUMMARY_COLUMNS).order_by(desc(Run.created_at)).limit(limit)
    if agent_id:
        versions = (await session.execute(select(AgentVersion.id, AgentVersion.spec["name"].astext)
                                          .where(AgentVersion.agent_id == agent_id))).all()
        if not versions:
            return []
        # Runs pin {Agent name: AgentVersion id}; match this Agent's own version ids, never just its name.
        q = q.where(or_(Run.agent_version_id.in_([v for v, _ in versions]),
                        *[Run.agent_versions.contains({name: str(v)}) for v, name in versions]))
    if status:
        q = q.where(Run.status == status)
    if workflow:
        q = q.where(Run.spec["name"].astext == workflow)
    if trigger:
        q = q.where(Run.trigger["kind"].astext == trigger)
    return [schemas.RunSummary.model_validate(row._mapping) for row in await session.execute(q)]


@app.get("/runs/{run_id}", tags=["runs"])
async def get_run(run_id: uuid.UUID, session: AsyncSession = Depends(db, scope="function")) -> schemas.RunDetail:
    run = await session.get(Run, run_id)
    if run is None:
        raise HTTPException(404, "unknown Run")
    steps = (await session.execute(select(Step).where(Step.run_id == run_id).order_by(Step.seq))).scalars().all()
    agent_rows = {v.id: v for v in (await session.execute(
        select(AgentVersion).where(AgentVersion.id.in_([s.agent_version_id for s in steps])))).scalars()}
    wf_version = (await session.get(WorkflowVersion, run.workflow_version_id)) if run.workflow_version_id else None
    handoffs = (await session.execute(select(Handoff).where(Handoff.run_id == run_id)
                                      .order_by(Handoff.created_at))).scalars()
    calls = (await session.execute(select(ToolCall).where(ToolCall.run_id == run_id)
                                   .order_by(ToolCall.created_at))).scalars()
    actions = (await session.execute(select(ProposedAction).where(ProposedAction.run_id == run_id)
                                     .order_by(ProposedAction.created_at))).scalars()
    base = _summary(run).model_dump()
    return schemas.RunDetail(
        **base, input=run.state.get("input", {}), state=run.state, spec=WorkflowSpec.model_validate(run.spec),
        limits=run.limits, skill_versions=run.skill_versions,
        workflow_version=wf_version.version if wf_version else None,
        steps=[schemas.StepOut(id=s.id, seq=s.seq, node_id=s.node_id, agent=agent_rows[s.agent_version_id].spec.get("name") if s.agent_version_id in agent_rows else "?",
                               agent_version=agent_rows[s.agent_version_id].version if s.agent_version_id in agent_rows else None,
                               status=s.status, status_reason=s.status_reason, tool_calls=s.tool_calls,
                               handoff_attempts=s.handoff_attempts, tokens_in=s.tokens_in, tokens_out=s.tokens_out,
                               cost_usd=float(s.cost_usd), started_at=s.started_at, ended_at=s.ended_at)
               for s in steps],
        handoffs=[schemas.HandoffOut.model_validate(h, from_attributes=True) for h in handoffs],
        tool_calls=[schemas.ToolCallOut.model_validate(c, from_attributes=True) for c in calls],
        proposed_actions=[schemas.ProposedActionSummary.model_validate(a, from_attributes=True) for a in actions])


@app.post("/runs/{run_id}/cancel", tags=["runs"])
async def cancel_run(run_id: uuid.UUID, session: AsyncSession = Depends(db, scope="function"),
                     principal: Principal = Depends(current_principal)) -> schemas.RunSummary:
    require(principal, Role.operator)
    run = await engine.request_cancel(session, run_id, principal.user)
    if run is None:
        raise HTTPException(404, "unknown Run")
    return _summary(run)


@app.get("/runs/{run_id}/events", tags=["runs"], response_model=list[schemas.EventOut])
async def run_events(run_id: uuid.UUID, after: int = Query(0, description="Return events with a larger id (cursor)"),
                     limit: int = Query(500, ge=1, le=2000),
                     session: AsyncSession = Depends(db, scope="function")) -> list[schemas.EventOut]:
    """A page of the Run's Event Log in id order; pass the last id back as `after` for the next page."""
    rows = (await session.execute(select(Event).where(Event.run_id == run_id, Event.id > after)
                                  .order_by(Event.id).limit(limit))).scalars()
    return [schemas.EventOut.model_validate(e, from_attributes=True) for e in rows]


async def _event_stream(request: Request, run_id: uuid.UUID | None, after: int) -> AsyncIterator[dict]:
    queue = broker.subscribe()
    try:
        last = after
        maker = get_sessionmaker()

        async def backlog() -> list[Event]:
            async with maker() as s:
                q = select(Event).where(Event.id > last).order_by(Event.id).limit(500)
                if run_id:
                    q = q.where(Event.run_id == run_id)
                return list((await s.execute(q)).scalars())

        while True:
            for e in await backlog():
                last = e.id
                yield {"id": str(e.id), "event": e.type,
                       "data": json.dumps(schemas.EventOut.model_validate(e, from_attributes=True).model_dump(mode="json"))}
            if await request.is_disconnected():
                return
            try:
                await asyncio.wait_for(queue.get(), timeout=15)
            except TimeoutError:
                yield {"event": "ping", "data": "{}"}
    finally:
        broker.unsubscribe(queue)


@app.get("/runs/{run_id}/stream", tags=["runs"], summary="Server-Sent Events for one Run")
async def run_stream(run_id: uuid.UUID, request: Request, after: int = 0) -> EventSourceResponse:
    return EventSourceResponse(_event_stream(request, run_id, after))


@app.get("/stream", tags=["runs"], summary="Server-Sent Events for every Run")
async def all_stream(request: Request, after: int | None = None, session: AsyncSession = Depends(db, scope="function")) -> EventSourceResponse:
    if after is None:
        after = (await session.execute(text("SELECT coalesce(max(id), 0) FROM events"))).scalar()
    return EventSourceResponse(_event_stream(request, None, after))


def include_routers() -> None:
    from yuno.api import routes  # noqa: F401  (later slices add routers there)

    for router in ROUTERS:
        app.include_router(router)


include_routers()
