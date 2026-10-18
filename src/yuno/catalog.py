"""Versioned configuration: Agents and Workflows. Every change creates a new version."""

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from yuno.db.models import Agent, AgentVersion, Workflow, WorkflowVersion
from yuno.domain.models import AgentSpec, WorkflowSpec
from yuno.orchestrator.validation import Problem, validate_workflow
from yuno.skills.checks import agent_skill_problems


class CatalogError(Exception):
    def __init__(self, message: str, problems: list[Problem] | None = None, status: int = 400):
        super().__init__(message)
        self.problems = problems or []
        self.status = status


async def agent_specs(session: AsyncSession) -> dict[str, AgentSpec]:
    rows = (await session.execute(
        select(AgentVersion).join(Agent, Agent.id == AgentVersion.agent_id)
        .where(Agent.deleted.is_(False), AgentVersion.version == Agent.current_version))).scalars().all()
    specs = [AgentSpec.model_validate(v.spec) for v in rows]
    return {s.name: s for s in specs}


async def save_agent(session: AsyncSession, spec: AgentSpec, by: str, agent_id: uuid.UUID | None = None) -> Agent:
    problems = await agent_skill_problems(session, spec)  # S10: every Tool an attached Skill mentions is usable
    if problems:
        raise CatalogError("agent is invalid", problems, status=422)
    if agent_id is None:
        existing = (await session.execute(select(Agent).where(Agent.name == spec.name))).scalar_one_or_none()
        if existing and not existing.deleted:
            raise CatalogError(f"an Agent named {spec.name!r} already exists", status=409)
        agent = existing or Agent(name=spec.name, current_version=0)
        agent.deleted = False
        session.add(agent)
        await session.flush()
    else:
        agent = await session.get(Agent, agent_id)
        if agent is None or agent.deleted:
            raise CatalogError("unknown Agent", status=404)
        if spec.name != agent.name:
            raise CatalogError("renaming an Agent is not supported; create a new one", status=400)
    agent.current_version += 1
    session.add(AgentVersion(agent_id=agent.id, version=agent.current_version, spec=spec.model_dump(mode="json"),
                             created_by=by))
    await session.flush()
    return agent


async def delete_agent(session: AsyncSession, agent_id: uuid.UUID) -> None:
    agent = await session.get(Agent, agent_id)
    if agent is None or agent.deleted:
        raise CatalogError("unknown Agent", status=404)
    users = []
    for wf, wv in (await session.execute(
            select(Workflow, WorkflowVersion).join(WorkflowVersion, WorkflowVersion.workflow_id == Workflow.id)
            .where(Workflow.deleted.is_(False), WorkflowVersion.version == Workflow.current_version))).all():
        if any(n.get("agent") == agent.name for n in wv.spec.get("nodes", [])):
            users.append(wf.name)
    if users:
        raise CatalogError(f"Agent {agent.name!r} is used by Workflows: {', '.join(sorted(users))}", status=409)
    agent.deleted = True


async def save_workflow(session: AsyncSession, spec: WorkflowSpec, by: str, workflow_id: uuid.UUID | None = None,
                        template: str | None = None) -> Workflow:
    problems = validate_workflow(spec, await agent_specs(session))
    if problems:
        raise CatalogError("workflow is invalid", problems, status=422)
    if workflow_id is None:
        existing = (await session.execute(select(Workflow).where(Workflow.name == spec.name))).scalar_one_or_none()
        if existing and not existing.deleted:
            raise CatalogError(f"a Workflow named {spec.name!r} already exists", status=409)
        wf = existing or Workflow(name=spec.name, current_version=0, template=template)
        wf.deleted = False
        session.add(wf)
        await session.flush()
    else:
        wf = await session.get(Workflow, workflow_id)
        if wf is None or wf.deleted:
            raise CatalogError("unknown Workflow", status=404)
        wf.name = spec.name
    wf.current_version += 1
    session.add(WorkflowVersion(workflow_id=wf.id, version=wf.current_version, spec=spec.model_dump(mode="json"),
                                created_by=by))
    await session.flush()
    return wf
