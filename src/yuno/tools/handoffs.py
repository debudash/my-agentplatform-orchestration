"""Accepting or rejecting a submitted Handoff: grounding checks and the per-Step handoff retry limit."""

import json
from typing import Any

from pydantic import ValidationError
from sqlalchemy import func, select

from yuno.db.events import emit
from yuno.db.models import Event, Handoff, Step
from yuno.db.session import session_scope
from yuno.domain.models import ToolErrorCode, ToolResult
from yuno.tools.context import StepContext, error
from yuno.tools.evidence import mentioned
from yuno.tools.guardrails import grounded_evidence

Problem = dict[str, str]


async def grounding_problems(step: StepContext, payload: dict[str, Any]) -> list[Problem]:
    """Every evidence ID a Handoff cites or writes in its text must come from a successful tool call in this Run."""
    cited: list[str] = payload.get("evidence_ids") or []
    problems: list[Problem] = []
    if step.agent.output_contract.requires_evidence and not cited:
        problems.append({"field": "evidence_ids", "problem": "this contract requires at least one evidence ID"})
    referenced = list(dict.fromkeys([*cited, *mentioned(payload)]))
    if referenced:
        known = await grounded_evidence(step.run_id, referenced)
        for eid in referenced:
            if eid not in known:
                where = "evidence_ids" if eid in cited else "text"
                problems.append({"field": where, "problem": f"{eid} is not the evidence_id of a successful tool "
                                                            "call in this Run"})
    return problems


async def submit(step: StepContext, payload: dict[str, Any]) -> ToolResult:
    """submit_handoff's body, shared by the tools server and the sandbox's own sandbox-tools server."""
    model = step.agent.output_contract.pydantic_model()
    try:
        valid = model.model_validate(payload).model_dump(mode="json")
    except ValidationError as exc:
        return await decide(step, None, [{"field": ".".join(map(str, e["loc"])), "problem": e["msg"]}
                                         for e in exc.errors()])
    return await decide(step, valid, await grounding_problems(step, valid))


async def decide(step: StepContext, valid: dict[str, Any] | None, problems: list[Problem]) -> ToolResult:
    """Store the Handoff or record the rejection, atomically per Step.

    The Step row is locked for the whole decision, so concurrent submissions see each other's rejections and a
    Handoff is never stored on a Step whose handoff retries are used up.
    """
    # ISS-020: invalid submit_handoff calls were returned to the Agent but never counted, so handoff_retries
    # bounded only the worker's re-prompts and an Agent could submit invalid Handoffs until the Step timed out.
    # Rejections are now counted, and the count, the exhausted check and the store happen under one lock on the
    # Step row, so parallel calls in one turn can't slip a Handoff past the limit.
    retries = step.limits.effective("handoff_retries")
    async with session_scope() as s:
        await s.execute(select(Step.id).where(Step.id == step.step_id).with_for_update())
        if (await s.execute(select(Handoff.id).where(Handoff.step_id == step.step_id))).first():
            return ToolResult(ok=True, data={"accepted": True, "note": "already submitted; stop now"})
        rejected = (await s.execute(select(func.count()).select_from(Event).where(
            Event.run_id == step.run_id, Event.step_id == step.step_id,
            Event.type == "handoff_rejected"))).scalar_one()
        if rejected > retries:
            return error(ToolErrorCode.LIMIT_EXCEEDED, f"No retries left ({retries}); the Step has failed. Stop.")
        if problems or valid is None:
            await emit(s, step.run_id, "handoff_rejected", {"problems": problems}, step_id=step.step_id)
            message = "Handoff rejected: " + json.dumps(problems)[:900]
            if rejected + 1 > retries:
                await emit(s, step.run_id, "handoff_retries_exhausted", {"rejected": rejected + 1,
                                                                         "retries": retries}, step_id=step.step_id)
                return error(ToolErrorCode.LIMIT_EXCEEDED, f"{message} No retries left ({retries}); the Step has "
                                                           "failed.")
            return error(ToolErrorCode.INVALID_ARGS, f"{message} Fix them and call submit_handoff again "
                                                     f"({retries - rejected} attempts left).")
        contract = step.agent.output_contract.name
        s.add(Handoff(run_id=step.run_id, step_id=step.step_id, node_id=step.node_id, agent=step.agent.name,
                      contract=contract, payload=valid))
        await emit(s, step.run_id, "handoff", {"agent": step.agent.name, "contract": contract, "payload": valid},
                   step_id=step.step_id)
    return ToolResult(ok=True, data={"accepted": True, "note": "Handoff accepted. Your Step is complete; stop."})
