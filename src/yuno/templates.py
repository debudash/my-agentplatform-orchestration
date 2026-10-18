"""Workflow Templates (S11): the entries of seeds/workflows.yaml with a `template:` key.

A template is one data file entry (story 104). Instantiating it saves a copy of its spec as a new Workflow, through
the same validation as any save, so the Agents it names must exist (they are seeded from seeds/agents.yaml).
"""

from pathlib import Path

import yaml
from sqlalchemy.ext.asyncio import AsyncSession

from yuno import catalog
from yuno.db.models import Workflow
from yuno.domain.models import TemplateOut, WorkflowTemplate

WORKFLOWS_FILE = Path(__file__).resolve().parents[2] / "seeds" / "workflows.yaml"


def load_templates(path: Path = WORKFLOWS_FILE) -> dict[str, WorkflowTemplate]:
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or []
    found = [WorkflowTemplate.model_validate({"name": entry["template"],
                                              "spec": {k: v for k, v in entry.items() if k != "template"}})
             for entry in raw if entry.get("template")]
    return {t.name: t for t in found}


async def describe(session: AsyncSession) -> list[TemplateOut]:
    agents = await catalog.agent_specs(session)
    return [TemplateOut(name=t.name, title=t.spec.name, description=t.spec.description, agents=t.agents,
                        missing_agents=[a for a in t.agents if a not in agents], spec=t.spec)
            for t in load_templates().values()]


async def instantiate(session: AsyncSession, name: str, workflow_name: str, by: str) -> Workflow:
    template = load_templates().get(name)
    if template is None:
        raise catalog.CatalogError(f"unknown Workflow Template {name!r}", status=404)
    spec = template.spec.model_copy(update={"name": workflow_name}, deep=True)
    return await catalog.save_workflow(session, spec, by)
