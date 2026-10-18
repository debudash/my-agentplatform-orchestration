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
from yuno.db.models import Agent, AgentVersion
from yuno.db.session import session_scope
from yuno.domain.models import AgentSpec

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


async def apply(prompts: str, model: str | None) -> list[tuple[uuid.UUID, AgentSpec]]:
    """Make each Agent's current version use the prompt set (and model); return what to restore."""
    wanted = prompt_set(prompts).agents
    restore: list[tuple[uuid.UUID, AgentSpec]] = []
    async with session_scope() as s:
        rows = (await s.execute(select(Agent, AgentVersion).join(AgentVersion, AgentVersion.agent_id == Agent.id)
                                .where(Agent.deleted.is_(False), AgentVersion.version == Agent.current_version))).all()
        for agent, version in rows:
            spec = AgentSpec.model_validate(version.spec)
            update = {}
            if spec.name in wanted and spec.system_prompt != wanted[spec.name]:
                update["system_prompt"] = wanted[spec.name]
            if model and spec.name in wanted and spec.model != model:  # the Agents the cases run
                update["model"] = model
            if update:
                await catalog.save_agent(s, spec.model_copy(update=update), BY, agent_id=agent.id)
                restore.append((agent.id, spec))
    return restore


async def restore(saved: list[tuple[uuid.UUID, AgentSpec]]) -> None:
    async with session_scope() as s:
        for agent_id, spec in saved:
            await catalog.save_agent(s, spec, BY, agent_id=agent_id)
