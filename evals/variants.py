"""Eval variants: run the cases with another prompt set (seeds/prompts/v<N>.yaml) or another model for every Agent.

A variant is applied as new Agent versions in platform_test before the cases run and undone afterwards (the
original specs are saved again as further versions). Runs pin their Agent versions, so each Run records the
prompts and model it ran with. Nothing changes when the current specs already match, so the baseline (v1, the
seeded model) makes no new versions and its Cassettes also replay for `make run`.
"""

import uuid
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select

from yuno import catalog
from yuno.db.models import Agent, AgentVersion, Workflow, WorkflowVersion
from yuno.db.session import session_scope
from yuno.domain.models import AgentSpec, WorkflowSpec

PROMPTS_DIR = Path(__file__).resolve().parents[1] / "seeds" / "prompts"
BY = "eval-variant"


class PromptSet(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: int
    hypothesis: str
    agents: dict[str, str]


def prompt_set(name: str) -> PromptSet:
    path = PROMPTS_DIR / f"{name}.yaml"
    if not path.exists():
        raise ValueError(f"unknown prompt set {name!r}: no {path.name} in seeds/prompts/")
    return PromptSet.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))


def plan(specs: dict[str, AgentSpec], prompts: PromptSet, model: str | None, targets: set[str]) -> dict[str, dict]:
    """The spec changes a variant makes, per Agent name: prompts for the set's Agents, the model for every
    Agent the selected cases run (`targets`)."""
    # ISS-114: `--model` changed only the Agents named in the prompt set, so a Workflow with any other Agent ran
    # on two models. Root cause: the model override reused the prompt set's Agent list. It now applies to every
    # Agent the selected cases' targets run, whatever the prompt set covers.
    changes: dict[str, dict] = {}
    for name, spec in specs.items():
        update = {}
        if name in prompts.agents and spec.system_prompt != prompts.agents[name]:
            update["system_prompt"] = prompts.agents[name]
        if model and name in targets and spec.model != model:
            update["model"] = model
        if update:
            changes[name] = update
    return changes


async def target_agents(targets: list[tuple[str, str]]) -> set[str]:
    """The Agents that `(kind, name)` targets run: the Agent itself, or every Agent node of the Workflow."""
    names = {name for kind, name in targets if kind == "agent"}
    async with session_scope() as s:
        for kind, name in targets:
            if kind != "workflow":
                continue
            version = (await s.execute(select(WorkflowVersion).join(Workflow, Workflow.id == WorkflowVersion.workflow_id)
                                       .where(Workflow.name == name, Workflow.deleted.is_(False),
                                              WorkflowVersion.version == Workflow.current_version))).scalar_one()
            names |= {n.agent for n in WorkflowSpec.model_validate(version.spec).nodes if n.agent}
    return names


async def apply(prompts: str, model: str | None, targets: set[str]) -> list[tuple[uuid.UUID, AgentSpec]]:
    """Make each Agent's current version follow the variant; return what to restore."""
    restore: list[tuple[uuid.UUID, AgentSpec]] = []
    async with session_scope() as s:
        rows = (await s.execute(select(Agent, AgentVersion).join(AgentVersion, AgentVersion.agent_id == Agent.id)
                                .where(Agent.deleted.is_(False), AgentVersion.version == Agent.current_version))).all()
        current = {AgentSpec.model_validate(v.spec).name: (a, AgentSpec.model_validate(v.spec)) for a, v in rows}
        changes = plan({n: spec for n, (_, spec) in current.items()}, prompt_set(prompts), model, targets)
        for name, update in changes.items():
            agent, spec = current[name]
            await catalog.save_agent(s, spec.model_copy(update=update), BY, agent_id=agent.id)
            restore.append((agent.id, spec))
    return restore


async def restore(saved: list[tuple[uuid.UUID, AgentSpec]]) -> None:
    async with session_scope() as s:
        for agent_id, spec in saved:
            await catalog.save_agent(s, spec, BY, agent_id=agent_id)
