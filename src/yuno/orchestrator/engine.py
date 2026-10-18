"""The orchestrator: Run lifecycle, the graph walk, limits and termination.

Only this module writes Run and Step status. Agents propose; this code decides what happens next.
"""

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from yuno.db.events import emit
from yuno.db.models import Agent, AgentVersion, Event, Handoff, ProposedAction, Run, Step, Workflow, WorkflowVersion
from yuno.domain.models import (
    APPROVAL_FIELD,
    DEFAULT_LIMITS,
    TERMINAL_RUN_STATUSES,
    AgentSpec,
    Edge,
    EndStatus,
    HandoffRecord,
    Limits,
    Node,
    ProposedActionKind,
    ProposedActionStatus,
    RunState,
    RunStatus,
    StepStatus,
    Trigger,
    WorkflowSpec,
)
from yuno.observability import tracing
from yuno.observability.logging import get_logger, log_fields
from yuno.orchestrator.conditions import evaluate
from yuno.settings import get_settings

log = get_logger("yuno.orchestrator")


class RunRejected(Exception):
    """A Run could not be started (unknown target, invalid workflow)."""


def platform_ceiling() -> Limits:
    s = get_settings()
    return Limits(max_steps=s.ceiling_max_steps, max_wall_seconds=s.ceiling_max_wall_seconds,
                  max_cost_usd=s.ceiling_max_cost_usd, max_tokens=s.ceiling_max_tokens,
                  max_tool_calls_per_step=s.ceiling_max_tool_calls_per_step,
                  step_timeout_seconds=s.ceiling_step_timeout_seconds)


def run_limits(workflow: WorkflowSpec) -> Limits:
    """Workflow limits with defaults filling the gaps, capped by the platform ceiling."""
    # ISS-079: the Workflow limits were merged with the ceiling before the defaults filled the gaps, and the merge
    # fills every gap with the ceiling, so an unset limit became the ceiling ($5, 1800 s) and DEFAULT_LIMITS never
    # applied. Defaults now fill the Workflow's unset limits first; the ceiling then caps the result.
    filled = {k: (v if v is not None else getattr(DEFAULT_LIMITS, k)) for k, v in workflow.limits.model_dump().items()}
    return Limits(**filled).merged_with(platform_ceiling())


def single_agent_workflow(agent: AgentSpec) -> WorkflowSpec:
    return WorkflowSpec(name=f"agent:{agent.name}", nodes=[
        Node(id="agent", kind="agent", agent=agent.name), Node(id="done", kind="end", end_status=EndStatus.completed)],
        edges=[Edge(id="finish", source="agent", target="done", is_default=True)], start="agent")


def now() -> datetime:
    return datetime.now(UTC)


async def _current_agent_versions(session: AsyncSession, names: set[str]) -> dict[str, AgentVersion]:
    rows = (await session.execute(
        select(AgentVersion).join(Agent, Agent.id == AgentVersion.agent_id)
        .where(Agent.name.in_(names), Agent.deleted.is_(False), AgentVersion.version == Agent.current_version)
    )).scalars().all()
    by_name = {AgentSpec.model_validate(v.spec).name: v for v in rows}
    missing = names - by_name.keys()
    if missing:
        raise RunRejected(f"unknown Agents: {sorted(missing)}")
    return by_name


async def create_run(session: AsyncSession, *, workflow_id: uuid.UUID | None = None,
                     agent_id: uuid.UUID | None = None, run_input: dict[str, Any] | None = None,
                     trigger: Trigger | None = None, schedule_id: uuid.UUID | None = None,
                     fire_time: datetime | None = None, run_id: uuid.UUID | None = None,
                     triggered_by: str | None = None, limits: Limits | None = None) -> Run:
    trigger = trigger or Trigger()
    workflow_version_id = agent_version_id = None
    if workflow_id is not None:
        wf = await session.get(Workflow, workflow_id)
        if wf is None or wf.deleted:
            raise RunRejected("unknown Workflow")
        wv = (await session.execute(select(WorkflowVersion).where(
            WorkflowVersion.workflow_id == wf.id, WorkflowVersion.version == wf.current_version))).scalar_one()
        spec = WorkflowSpec.model_validate(wv.spec)
        workflow_version_id = wv.id
    elif agent_id is not None:
        agent = await session.get(Agent, agent_id)
        if agent is None or agent.deleted:
            raise RunRejected("unknown Agent")
        av = (await session.execute(select(AgentVersion).where(
            AgentVersion.agent_id == agent.id, AgentVersion.version == agent.current_version))).scalar_one()
        spec = single_agent_workflow(AgentSpec.model_validate(av.spec))
        agent_version_id = av.id
    else:
        raise RunRejected("give a workflow_id or an agent_id")

    names = {n.agent for n in spec.nodes if n.kind == "agent" and n.agent}
    versions = await _current_agent_versions(session, names)
    # Limits given when starting a Run can only tighten the Workflow's: the lowest value wins.
    limits = run_limits(spec).merged_with(limits)
    state = RunState(input=run_input or {}, current_node=spec.start)
    run_id = run_id or uuid.uuid4()
    run = Run(id=run_id, workflow_version_id=workflow_version_id, agent_version_id=agent_version_id,
              status=RunStatus.queued, state=state.model_dump(mode="json"), spec=spec.model_dump(mode="json"),
              agent_versions={k: str(v.id) for k, v in versions.items()}, limits=limits.model_dump(mode="json"),
              trigger=trigger.model_dump(mode="json"), triggered_by=triggered_by or trigger.by,
              trace_id=tracing.start_run_trace(run_id),  # S12: the request's trace, or a new one
              schedule_id=schedule_id, fire_time=fire_time)
    session.add(run)
    await session.flush()
    await emit(session, run.id, "run_created", {"workflow": spec.name, "trigger": trigger.model_dump(mode="json"),
                                                 "limits": limits.model_dump(exclude_none=True)})
    await _queue_step(session, run, spec, spec.start, versions)
    return run


async def _queue_step(session: AsyncSession, run: Run, spec: WorkflowSpec, node_id: str,
                      versions: dict[str, Any] | None = None) -> Step:
    node = next(n for n in spec.nodes if n.id == node_id)
    version_id = (versions or {}).get(node.agent)
    if version_id is None:
        version_id = uuid.UUID(run.agent_versions[node.agent])
    elif isinstance(version_id, AgentVersion):
        version_id = version_id.id
    seq = run.step_count + 1
    step = Step(run_id=run.id, seq=seq, node_id=node_id, agent_version_id=version_id, status=StepStatus.queued)
    session.add(step)
    run.step_count = seq
    await session.flush()
    await emit(session, run.id, "step_queued", {"node": node_id, "agent": node.agent, "seq": seq}, step_id=step.id)
    return step


async def finish_run(session: AsyncSession, run: Run, status: RunStatus, reason: str | None = None) -> None:
    if RunStatus(run.status) in TERMINAL_RUN_STATUSES:
        return
    run.status = status
    run.status_reason = reason
    run.ended_at = now()
    state = RunState.model_validate(run.state)
    state.outcome = status.value if not reason else f"{status.value}:{reason}"
    run.state = state.model_dump(mode="json")
    await session.execute(update(Step).where(Step.run_id == run.id, Step.status == StepStatus.queued)
                          .values(status=StepStatus.aborted, status_reason=f"run {status.value}"))
    # ISS-030: an action approved (or still pending) when its Run ended was carried out anyway, because the
    # executor claimed by action status alone. A finished Run now resolves its open actions in this same
    # transaction, and the executor only claims actions of Runs still awaiting approval.
    closed = ProposedActionStatus.expired if status == RunStatus.approval_expired else ProposedActionStatus.cancelled
    stopped = (await session.execute(
        update(ProposedAction).where(ProposedAction.run_id == run.id, ProposedAction.status.in_(
            [ProposedActionStatus.pending, ProposedActionStatus.approved]))
        .values(status=closed, lease_until=None).returning(ProposedAction.id))).scalars().all()
    for action_id in stopped:
        await emit(session, run.id, f"action_{closed.value}", {"proposed_action_id": str(action_id),
                                                               "reason": f"run {status.value}"})
    await emit(session, run.id, "run_finished", {"status": status.value, "reason": reason,
                                                 "cost_usd": float(run.cost_usd), "tokens_in": run.tokens_in,
                                                 "tokens_out": run.tokens_out})
    log.info("run finished", extra=log_fields(run_id=str(run.id), status=status.value, reason=reason))


def run_seconds(run: Run) -> float:
    """Wall-clock time a Run has spent working: since it started, minus time awaiting approval (A18)."""
    if run.started_at is None:
        return 0.0
    waited = float(run.state.get("approval_wait_seconds", 0.0))  # a human's decision time is not Run time
    return (now() - run.started_at).total_seconds() - waited


def past_wall_clock(run: Run) -> bool:
    limit = Limits(**run.limits).max_wall_seconds
    return limit is not None and run_seconds(run) > limit


def limit_breach(run: Run) -> str | None:
    """Run-level limits checked before every Step. Returns the limit name if one is exceeded."""
    limits = Limits(**run.limits)
    if past_wall_clock(run):
        return "time"
    if limits.max_cost_usd is not None and float(run.cost_usd) >= limits.max_cost_usd:
        return "cost"
    if limits.max_tokens is not None and run.tokens_in + run.tokens_out >= limits.max_tokens:
        return "tokens"
    return None


def choose_edge(spec: WorkflowSpec, node_id: str, payload: dict[str, Any]) -> Edge | None:
    edges = sorted((e for e in spec.edges if e.source == node_id), key=lambda e: (e.is_default, e.order))
    for edge in edges:
        if not edge.is_default and evaluate(edge.condition, payload):
            return edge
    return next((e for e in edges if e.is_default or e.condition is None), None)


async def advance(session: AsyncSession, run: Run, step: Step) -> None:
    """After a Step submits its Handoff: record it in the Run State and walk to the next node."""
    spec = WorkflowSpec.model_validate(run.spec)
    state = RunState.model_validate(run.state)
    handoff = (await session.execute(select(Handoff).where(Handoff.step_id == step.id))).scalar_one()
    state.handoffs.append(HandoffRecord(step_id=step.id, node_id=step.node_id, agent=handoff.agent,
                                        contract=handoff.contract, payload=handoff.payload, at=handoff.created_at))
    if handoff.contract == "ReviewVerdict" and handoff.payload.get("verdict") == "reject":
        state.review_feedback.append(str(handoff.payload.get("feedback", "")))

    pending = (await session.execute(select(func.count()).select_from(ProposedAction).where(
        ProposedAction.step_id == step.id, ProposedAction.kind == ProposedActionKind.side_effect,
        ProposedAction.status == ProposedActionStatus.pending))).scalar()
    if pending:
        run.state = state.model_dump(mode="json")
        run.status = RunStatus.awaiting_approval
        await emit(session, run.id, "awaiting_approval", {"node": step.node_id, "pending": pending})
        return
    await route_from(session, run, spec, state, step.node_id, handoff.payload)


async def route_from(session: AsyncSession, run: Run, spec: WorkflowSpec, state: RunState, node_id: str,
                     payload: dict[str, Any]) -> None:
    edge = choose_edge(spec, node_id, payload)
    if edge is None:
        run.state = state.model_dump(mode="json")
        await finish_run(session, run, RunStatus.failed, f"no edge from {node_id}")
        return
    target = edge.target
    if edge.max_traversals is not None:
        used = state.loop_counts.get(edge.id, 0)
        if used >= edge.max_traversals:
            await emit(session, run.id, "loop_exhausted", {"edge": edge.id, "limit": edge.max_traversals,
                                                           "on_exhausted": edge.on_exhausted})
            target = edge.on_exhausted or target
            if edge.on_exhausted is None:
                run.state = state.model_dump(mode="json")
                await finish_run(session, run, RunStatus.limit_exceeded, "loops")
                return
        else:
            state.loop_counts[edge.id] = used + 1
    await emit(session, run.id, "routed", {"from": node_id, "edge": edge.id, "to": target,
                                           "loop": state.loop_counts.get(edge.id), "max": edge.max_traversals,
                                           "label": edge.label, "default": edge.is_default,
                                           "condition": edge.condition.model_dump(mode="json")
                                           if edge.condition else None})
    node = next(n for n in spec.nodes if n.id == target)
    state.current_node = target
    run.state = state.model_dump(mode="json")
    if node.kind == "end":
        status = {EndStatus.completed: RunStatus.completed, EndStatus.failed: RunStatus.failed,
                  EndStatus.rejected: RunStatus.rejected}[node.end_status or EndStatus.completed]
        await finish_run(session, run, status, None if status == RunStatus.completed else f"end node {target}")
        return
    limits = Limits(**run.limits)
    if limits.max_steps is not None and run.step_count >= limits.max_steps:
        await finish_run(session, run, RunStatus.limit_exceeded, "steps")
        return
    breach = limit_breach(run)
    if breach:
        await finish_run(session, run, RunStatus.limit_exceeded, breach)
        return
    await _queue_step(session, run, spec, target)


async def resume_after_decisions(session: AsyncSession, run: Run, step: Step,
                                 actions: list[ProposedAction]) -> None:
    """Every Proposed Action of the awaiting Step is decided and carried out: walk on from the proposing node.

    Edges see the Step's Handoff payload plus `approval` ("approved", or "rejected" if any was rejected).
    A failed execution fails the Run; an expired action ends it as approval_expired.
    """
    if run.status != RunStatus.awaiting_approval:
        return
    statuses = {a.status for a in actions}
    state = RunState.model_validate(run.state)
    if step.ended_at is not None:
        state.approval_wait_seconds += max((now() - step.ended_at).total_seconds(), 0.0)
    run.state = state.model_dump(mode="json")
    if ProposedActionStatus.expired in statuses:
        await finish_run(session, run, RunStatus.approval_expired, "a Proposed Action expired")
        return
    if ProposedActionStatus.failed in statuses:
        await finish_run(session, run, RunStatus.failed, "a Proposed Action failed to execute")
        return
    approval = "rejected" if ProposedActionStatus.rejected in statuses else "approved"
    handoff = (await session.execute(select(Handoff).where(Handoff.step_id == step.id))).scalar_one()
    run.status = RunStatus.running
    await emit(session, run.id, "approval_resolved", {"node": step.node_id, APPROVAL_FIELD: approval,
                                                      "actions": len(actions)})
    await route_from(session, run, WorkflowSpec.model_validate(run.spec), state, step.node_id,
                     {**handoff.payload, APPROVAL_FIELD: approval})


async def cancel_reason(session: AsyncSession, run_id: uuid.UUID) -> str:
    """'cancelled by <user>', from the Run's cancel request."""
    # ISS-075: a Run cancelled while a Step was running ended as plain "cancelled": only request_cancel (no Step
    # running) put the user in the reason. Whoever finishes the Run now reads the user from the cancel_requested event.
    by = (await session.execute(select(Event.data["by"].astext).where(
        Event.run_id == run_id, Event.type == "cancel_requested").order_by(Event.id).limit(1))).scalar()
    return f"cancelled by {by}" if by else "cancelled"


async def request_cancel(session: AsyncSession, run_id: uuid.UUID, by: str) -> Run | None:
    run = await session.get(Run, run_id, with_for_update=True)
    if run is None:
        return None
    if RunStatus(run.status) in TERMINAL_RUN_STATUSES:
        return run
    run.cancel_requested = True
    await emit(session, run.id, "cancel_requested", {"by": by})
    running = (await session.execute(select(func.count()).select_from(Step).where(
        Step.run_id == run.id, Step.status == StepStatus.running))).scalar()
    if not running:
        await finish_run(session, run, RunStatus.cancelled, f"cancelled by {by}")
    return run
