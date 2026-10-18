"""ISS-114: a model variant skipped Agents outside the prompt set, and a failing restore skipped the resets after it.
Found by: S13 /code-review (`--model` changed only the four prompt-set Agents, so a Workflow with another Agent
would mix models; one exception in the runner's finally block left the status fixture and seed unreset).
"""

import pytest
from evals import variants
from evals.runner import cleanup

from yuno.domain.models import AgentSpec


def _spec(name: str, prompt: str = "p", model: str = "claude-haiku-5-5") -> AgentSpec:
    return AgentSpec(name=name, role="r", system_prompt=prompt, model=model, tools=[])


def test_iss114_model_override_reaches_every_target_agent() -> None:
    specs = {"Analyst": _spec("Analyst"), "Coder": _spec("Coder"), "Probe": _spec("Probe")}
    prompts = variants.PromptSet(version=9, hypothesis="h", agents={"Analyst": "new"})
    plan = variants.plan(specs, prompts, "claude-sonnet-5-5", targets={"Analyst", "Coder"})
    assert plan == {"Analyst": {"system_prompt": "new", "model": "claude-sonnet-5-5"},
                    "Coder": {"model": "claude-sonnet-5-5"}}, "Probe is in no case target, so it stays"
    assert variants.plan(specs, prompts, None, targets={"Coder"}) == {"Analyst": {"system_prompt": "new"}}


async def test_iss114_cleanup_runs_every_step_even_when_one_fails() -> None:
    ran = []

    async def ok(name: str) -> None:
        ran.append(name)

    async def boom() -> None:
        ran.append("restore")
        raise RuntimeError("restore failed")

    with pytest.raises(RuntimeError, match="restore failed"):
        await cleanup([lambda: ok("stop"), boom, lambda: ok("fixture"), lambda: ok("seed")])
    assert ran == ["stop", "restore", "fixture", "seed"]
