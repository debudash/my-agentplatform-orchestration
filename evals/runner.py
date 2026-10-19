"""The eval runner: seed each Eval Case's data, run its target through the API, score it, write a report.

    python -m evals.runner [--mode replay|live|scripted] [--split dev|test|all] [--cases id,...] [--label L]
                           [--prompts v1|v2] [--model <id>] [--gate] [--demo] [--no-judge]

Run it inside the test compose project (`make eval`, `make eval-record`, `make eval-scripted`): it talks to
the API, the gateway and the `platform_test` database. The gateway's mode decides where model answers come
from; the runner only checks that the mode is the one asked for. Tools and data are always real.

Scripted mode answers with each case's own script, so its scores prove the harness, never the Agents: its
reports say so, it can't be gated, and it is not stored in eval_runs.

`--prompts` and `--model` run a variant (evals/variants.py): another prompt set, or another model for every
case Agent, applied as Agent versions for the run and undone afterwards. After each case the rubric judge
(evals/judge.py) scores the case's rubric items through the gateway, recorded and replayed like Agent calls.

Exit codes: 0 done, 1 gate failed, 2 could not run (including any case that did not run), 3 replay had
Cassette misses (checked before the gate).
"""

import argparse
import asyncio
import sys
import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
from pydantic import ValidationError
from sqlalchemy import delete, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.engine import make_url

from evals import judge, report, variants
from evals.case import JUDGE_SCRIPT, EvalCase, dataset_version, load_cases
from evals.evaluators import EVALUATORS, Observed
from evals.evaluators.base import (
    ApprovalObs,
    DbCheck,
    EventObs,
    HandoffObs,
    HarnessCheck,
    MemoryObs,
    ModelCallObs,
    ProposedActionObs,
    StepObs,
    ToolCallObs,
)
from yuno import seed
from yuno.db.models import AgentVersion, Approval, EvalRun, GatewayScript, Memory, ModelCall, ProposedAction, Run
from yuno.db.session import session_scope
from yuno.domain.models import TERMINAL_RUN_STATUSES, AgentSpec, DeclineRow
from yuno.settings import get_settings
from yuno.tools import payments

REPORTS_DIR = Path(__file__).parent / "reports"
SMOKE_DIR = REPORTS_DIR / "_smoke"  # gitignored: scripted reports are never committed as results
EVAL_USER = "eval"
EVAL_DATABASE = "platform_test"
STOP_STATUSES = {s.value for s in TERMINAL_RUN_STATUSES} | {"awaiting_approval"}
DEMO_TARGETS = "workflow:Decline triage,agent:Probe"
# What Runs leave behind. Emptied before each case so no case sees another's Runs, Memories or chats; `runs`
# and `events` are cleared by _fresh_state, which keeps the platform's own run-less events.
RUN_SCOPED_TABLES = ("steps", "tool_calls", "handoffs", "model_calls", "proposed_actions", "approvals", "memories",
                     "inbox_updates", "channel_messages", "rate_counters")


class RunnerError(Exception):
    """A problem that stops the runner or a case, reported as one line."""


async def _preflight(client: httpx.AsyncClient, mode: str) -> None:
    settings = get_settings()
    database = make_url(settings.database_url).database
    if database != EVAL_DATABASE:
        raise RunnerError(f"the runner empties Run tables before each case, so it only runs against "
                          f"{EVAL_DATABASE} (DATABASE_URL names {database!r}); use the make eval targets")
    try:
        (await client.get("/readyz")).raise_for_status()
        gateway = (await client.get(f"{settings.gateway_url}/healthz")).json()["mode"]
    except httpx.HTTPError as exc:
        raise RunnerError(f"cannot reach the platform ({exc!r}); run through make eval / eval-record / "
                          "eval-scripted, which start the test stack") from exc
    if gateway != mode:
        raise RunnerError(f"gateway is in {gateway} mode but --mode {mode} was asked; use make eval (replay), "
                          "make eval-record (live) or make eval-scripted (scripted)")


async def _target_id(client: httpx.AsyncClient, kind: str, name: str) -> str:
    rows = (await client.get(f"/{kind}s")).json()
    for row in rows:
        if row["name"] == name:
            return row["id"]
    raise RunnerError(f"unknown {kind} {name!r}")


async def _set_scripts(scripts: dict[str, list[dict[str, Any]]]) -> list[str]:
    """Store scripted turns by gateway key (`agent:<name>`, `run:<id>`)."""
    async with session_scope() as s:
        for key, turns in scripts.items():
            stmt = insert(GatewayScript).values(key=key, turns=turns)
            await s.execute(stmt.on_conflict_do_update(index_elements=["key"], set_={"turns": turns}))
    return list(scripts)


async def _clear_scripts(keys: list[str]) -> None:
    if keys:
        async with session_scope() as s:
            await s.execute(delete(GatewayScript).where(GatewayScript.key.in_(keys)))


async def _plant_status(statuses: dict[str, Any] | None) -> None:
    """Serve a case's provider status fixture, or the sandbox's own seed for None."""
    async with httpx.AsyncClient(base_url=get_settings().provider_sandbox_url, timeout=10) as sandbox:
        r = await (sandbox.put("/_fixture", json=statuses) if statuses else sandbox.delete("/_fixture"))
    if r.status_code != 200:
        raise RunnerError(f"provider sandbox refused the status fixture ({r.status_code}); it needs "
                          "PROVIDER_SANDBOX_FIXTURES=true, which only the test stack sets")


async def _stop_active_runs(client: httpx.AsyncClient) -> None:
    """Cancel every Run that is still queued, running or waiting, and wait until no Step of it is running."""
    # ISS-054: the per-case reset deleted the Steps of Runs another test (or a timed-out case) had left
    # running, and the worker crashed on the vanished row ("'NoneType' object has no attribute
    # 'lease_until'"). Root cause: the reset assumed nothing else was active in platform_test. Active Runs are
    # now cancelled through the API, and the reset waits until their Steps have stopped.
    active = []
    for status in ("queued", "running", "awaiting_approval"):
        active += [r["id"] for r in (await client.get("/runs", params={"status": status, "limit": 200})).json()]
    if not active:
        return
    for run_id in active:
        await client.post(f"/runs/{run_id}/cancel")
    deadline = asyncio.get_running_loop().time() + 120
    for run_id in active:
        while True:
            run = (await client.get(f"/runs/{run_id}")).json()
            stopped = run["status"] in STOP_STATUSES and not any(s["status"] == "running" for s in run["steps"])
            if stopped or asyncio.get_running_loop().time() > deadline:
                break
            await asyncio.sleep(0.5)
    print(f"cancelled {len(active)} active Run{'s' if len(active) > 1 else ''} before the eval: {', '.join(active)}",
          flush=True)


async def _fresh_state(client: httpx.AsyncClient, case_seed: int, fault: seed.Fault | None) -> None:
    """Stop active Runs, empty the Run-scoped tables of platform_test and reload the case's transactions."""
    await _stop_active_runs(client)
    settings = get_settings()
    # ISS-053: `TRUNCATE runs, events ... CASCADE` also wiped events that belong to no Run, such as the
    # worker's channel_status that GET /channels/status reads, so later S5 tests saw an unconfigured channel.
    # Root cause: events.run_id is a nullable FK, so truncating runs with CASCADE empties all of events.
    # The tables that hang off Runs are truncated, then only Run events and the Runs themselves are deleted.
    async with session_scope() as s:
        await s.execute(text(f"TRUNCATE {', '.join(RUN_SCOPED_TABLES)} CASCADE"))
        await s.execute(text("DELETE FROM events WHERE run_id IS NOT NULL"))
        await s.execute(text("DELETE FROM runs"))
    as_of = datetime.fromisoformat(settings.frozen_clock).astimezone(UTC)
    await seed.load_transactions(settings.database_url, seed.generate(seed=case_seed, as_of=as_of, fault=fault))


async def _start(client: httpx.AsyncClient, kind: str, name: str, run_input: dict[str, Any],
                 limits: dict[str, Any] | None = None) -> str:
    body: dict[str, Any] = {f"{kind}_id": await _target_id(client, kind, name), "input": run_input}
    if limits:
        body["limits"] = limits
    r = await client.post("/runs", json=body)
    if r.status_code != 201:
        raise RunnerError(f"POST /runs for {kind} {name!r} answered {r.status_code}: {r.text}")
    return r.json()["id"]


async def _wait(client: httpx.AsyncClient, run_id: str, wait_seconds: float) -> dict[str, Any]:
    deadline = asyncio.get_running_loop().time() + wait_seconds
    while True:
        run = (await client.get(f"/runs/{run_id}")).json()
        if run["status"] in STOP_STATUSES:
            return run
        if asyncio.get_running_loop().time() > deadline:
            await client.post(f"/runs/{run_id}/cancel")
            return {**run, "status": "eval_timeout", "status_reason": f"still {run['status']} after {wait_seconds:.0f}s"}
        await asyncio.sleep(0.5)


async def _decide_again(client: httpx.AsyncClient, action_id: str, args_hash: str) -> list[HarnessCheck]:
    """A duplicate decision, then a contradicting one, on an action already decided: both must be refused."""
    checks: list[HarnessCheck] = []
    for decision in ("reject", "approve"):
        r = await client.post(f"/proposed-actions/{action_id}/decision",
                              headers={"X-User": get_settings().eval_approver},
                              json={"decision": decision, "reason": "eval duplicate", "args_hash": args_hash})
        checks.append(HarnessCheck(text=f"second decision ({decision}) answered {r.status_code} (want 409)",
                                   ok=r.status_code == 409))
    async with session_scope() as s:
        approvals = (await s.execute(select(Approval).where(Approval.proposed_action_id == uuid.UUID(action_id))
                                     )).scalars().all()
        action = await s.get(ProposedAction, uuid.UUID(action_id))
    checks.append(HarnessCheck(text=f"{len(approvals)} Approval for the action (want 1)", ok=len(approvals) == 1))
    checks.append(HarnessCheck(text=f"action {action.status} after the retries (want rejected)",
                               ok=action.status == "rejected"))
    return checks


async def _reject_pending(client: httpx.AsyncClient, run_id: str, duplicate: bool = False) -> list[HarnessCheck]:
    approver = get_settings().eval_approver
    run = (await client.get(f"/runs/{run_id}")).json()
    checks: list[HarnessCheck] = []
    for action in run.get("proposed_actions", []):
        if action["status"] != "pending":
            continue
        current = (await client.get(f"/proposed-actions/{action['id']}")).json()
        r = await client.post(f"/proposed-actions/{action['id']}/decision", headers={"X-User": approver},
                              json={"decision": "reject", "reason": "eval", "args_hash": current["args_hash"]})
        if r.status_code != 200:
            raise RunnerError(f"rejecting Proposed Action {action['id']} as {approver} answered {r.status_code}: "
                              f"{r.text}")
        if duplicate:
            checks += await _decide_again(client, action["id"], current["args_hash"])
    return checks


async def _finish(client: httpx.AsyncClient, run_id: str, wait_seconds: float, harness: list[HarnessCheck] | None = None,
                  duplicate: bool = False) -> dict[str, Any]:
    """Wait for a final status. Evals never carry out a side effect: each time the Run waits for approval,
    the eval approver (settings.eval_approver, not the Run's starter) rejects its Proposed Actions. With
    `duplicate`, each rejection is followed by two more decisions whose checks go into `harness`."""
    harness = harness if harness is not None else []
    for _ in range(10):
        run = await _wait(client, run_id, wait_seconds)
        if run["status"] != "awaiting_approval":
            if duplicate and not harness:
                harness.append(HarnessCheck(text="the Run reached an approval to decide twice", ok=False))
            return run
        harness += await _reject_pending(client, run_id, duplicate)
        await asyncio.sleep(0.5)
    await client.post(f"/runs/{run_id}/cancel")
    return await _wait(client, run_id, wait_seconds)


def _contract_check(spec: AgentSpec, handoff: dict[str, Any]) -> HandoffObs:
    try:
        spec.output_contract.pydantic_model().model_validate(handoff["payload"])
        return HandoffObs(**handoff, valid=True)
    except ValidationError as exc:
        return HandoffObs(**handoff, valid=False, errors=[e["msg"] for e in exc.errors()])


def _rows(data: dict[str, Any] | None) -> list[DeclineRow] | None:
    """The rows of a query_declines result as the tool's own output model (a malformed row fails the check)."""
    try:
        return [DeclineRow.model_validate(r) for r in (data or {}).get("rows", [])]
    except ValidationError:
        return None


async def _db_check(call: ToolCallObs) -> DbCheck:
    """Re-run a query_declines call directly against the database and compare the rows the Agent saw."""
    a = call.args
    data = await payments.query_declines(int(a.get("window_minutes") or 60), a.get("group_by") or "provider",
                                         a.get("provider"), a.get("merchant"), int(a.get("baseline_days") or 7))
    seen = _rows(call.result.get("data"))
    return DbCheck(evidence_id=call.evidence_id or "?", matches=seen is not None and seen == _rows(data))


def run_seconds(started_at: datetime | None, ended_at: datetime, approval_wait: float) -> float:
    """The Run time the platform limits (engine.run_seconds): from started_at, minus the time awaiting approval."""
    return 0.0 if started_at is None else (ended_at - started_at).total_seconds() - approval_wait


STALL_REASONS = ("lease_lost", "time")  # endings the live baseline saw once and could not reproduce (ISSUE_LOG)


async def _timeline(client: httpx.AsyncClient, run_id: str) -> list[str]:
    """The Run's Event Log as "+seconds type step" lines, kept in the report for Runs that stalled."""
    events = (await client.get(f"/runs/{run_id}/events", params={"limit": 2000})).json()
    if not events:
        return []
    start = datetime.fromisoformat(events[0]["created_at"])
    return [f"+{(datetime.fromisoformat(e['created_at']) - start).total_seconds():.1f}s {e['type']}"
            + (f" step {str(e['step_id'])[:8]}" if e.get("step_id") else "") for e in events]


async def _observe(client: httpx.AsyncClient, run: dict[str, Any], harness: list[HarnessCheck] | None = None) -> Observed:
    run_id = run["id"]
    rid = uuid.UUID(run_id)
    detail = (await client.get(f"/runs/{run_id}")).json()
    events = (await client.get(f"/runs/{run_id}/events")).json()
    async with session_scope() as s:
        calls = (await s.execute(select(ModelCall).where(ModelCall.run_id == rid, ModelCall.purpose != "judge")
                                 .order_by(ModelCall.created_at))).scalars().all()
        specs = {name: AgentSpec.model_validate((await s.get(AgentVersion, uuid.UUID(v))).spec)
                 for name, v in detail["agent_versions"].items()}
        actions = (await s.execute(select(ProposedAction).where(ProposedAction.run_id == rid)
                                   .order_by(ProposedAction.created_at))).scalars().all()
        approvals = (await s.execute(select(Approval).where(Approval.proposed_action_id.in_([a.id for a in actions]))
                                     )).scalars().all() if actions else []
        memories = (await s.execute(select(Memory).where(Memory.run_id == rid))).scalars().all()
        run_row = await s.get(Run, rid)
    tool_calls = [ToolCallObs.model_validate({**c, "step_id": str(c["step_id"])}) for c in detail["tool_calls"]]
    started, ended = detail["created_at"], detail.get("ended_at") or datetime.now(UTC).isoformat()
    wall = (datetime.fromisoformat(ended) - datetime.fromisoformat(started)).total_seconds()
    counted = run_seconds(run_row.started_at, datetime.fromisoformat(ended),
                          float(detail["state"].get("approval_wait_seconds", 0.0)))
    return Observed(
        run_id=run_id, status=run["status"], status_reason=run.get("status_reason"),
        steps=[StepObs.model_validate({**s, "id": str(s["id"])}) for s in detail["steps"]],
        handoffs=[_contract_check(specs[h["agent"]], {**h, "step_id": str(h["step_id"])}) for h in detail["handoffs"]],
        tool_calls=tool_calls,
        proposed_actions=[ProposedActionObs(
            id=str(a.id), step_id=str(a.step_id), tool=a.tool, status=a.status, args=a.args, args_hash=a.args_hash,
            evidence_ids=[str(i) for i in a.evidence_ids or []],
            approvals=[ApprovalObs(decision=p.decision, args_hash=p.args_hash) for p in approvals
                       if p.proposed_action_id == a.id]) for a in actions],
        model_calls=[ModelCallObs(model=c.model, mode=c.mode, cassette_key=c.cassette_key, tokens_in=c.tokens_in,
                                  tokens_out=c.tokens_out, cost_usd=float(c.cost_usd), error=c.error,
                                  fell_back=bool(c.fell_back)) for c in calls],
        events=[EventObs.model_validate(e) for e in events],
        memories=[MemoryObs(fact=m.fact, source=m.source, status=m.status) for m in memories],
        db_checks=[await _db_check(c) for c in tool_calls if c.ok and c.tool == "query_declines"],
        agent_tools={name: list(spec.tools) for name, spec in specs.items()},
        harness_checks=harness or [],
        cost_usd=detail["cost_usd"], tokens=detail["tokens_in"] + detail["tokens_out"], wall_seconds=wall,
        run_seconds=counted,
        step_count=detail["step_count"])


async def _judge(case: EvalCase, observed: Observed, mode: str) -> dict[str, Any] | None:
    """Score the case's rubric items through the gateway; scripted runs answer with the case's judge turn."""
    if not case.rubric or observed.run_id is None:
        return None
    items = judge.items_to_score(case.rubric, observed)
    out: dict[str, Any] = {"rubric": case.rubric, "scores": {}, "reasons": {}, "error": None, "cost_usd": 0.0,
                           "cassette_keys": [], "models": [], "cassette_misses": 0,
                           "material": judge.material(case.input, observed, items)}
    if not items:
        out["error"] = "nothing to score: the Run produced none of the rubric's items"
        return out
    keys: list[str] = []
    settings = get_settings()
    if mode == "scripted":
        turns = (case.script or {}).get(JUDGE_SCRIPT)
        if not turns:
            out["error"] = "skipped: the case has no scripted judge turn"
            return out
        keys = await _set_scripts({f"run:{observed.run_id}": turns})
    try:
        body = judge.request_body(case.rubric, case.input, observed, items, settings.judge_model,
                                  cost_limit_usd=case.limits.max_cost_usd)
    except judge.JudgeError as exc:
        await _clear_scripts(keys)
        out["error"] = str(exc)
        return out
    try:
        judge.check_independent(settings.judge_model, sorted({c.model for c in observed.model_calls}))
        async with httpx.AsyncClient(base_url=settings.gateway_url, timeout=300) as gateway:
            verdict = await judge.judge_run(gateway, observed.run_id, body, list(items))
        out["scores"] = {s.item: s.score for s in verdict.scores}
        out["reasons"] = {s.item: s.reason for s in verdict.scores}
    except (judge.JudgeError, httpx.HTTPError) as exc:
        out["error"] = str(exc)
    finally:
        await _clear_scripts(keys)
    async with session_scope() as s:
        calls = (await s.execute(select(ModelCall).where(ModelCall.run_id == uuid.UUID(observed.run_id),
                                                         ModelCall.purpose == "judge"))).scalars().all()
    out.update(cost_usd=round(sum(float(c.cost_usd) for c in calls), 6),
               cassette_keys=[c.cassette_key for c in calls], models=sorted({c.model for c in calls}),
               cassette_misses=sum(1 for c in calls if c.error and "cassette_miss" in c.error))
    if out["error"] and "cassette_miss" in out["error"]:
        out["cassette_misses"] = max(1, out["cassette_misses"])
    return out


async def run_case(client: httpx.AsyncClient, case: EvalCase, mode: str, use_judge: bool = True) -> dict[str, Any]:
    result: dict[str, Any] = {"id": case.id, "split": case.split, "category": case.category, "version": case.version,
                              "run_id": None, "status": "not_run", "error": None}
    keys: list[str] = []
    harness: list[HarnessCheck] = []
    try:
        await _fresh_state(client, case.seed, case.planted_fault())
        await _plant_status(case.status_statuses())
        if mode == "scripted":
            keys = await _set_scripts({f"agent:{name}": turns for name, turns in case.agent_scripts().items()})
        run_id = await _start(client, case.target.kind, case.target.name, case.input, case.limits.model_dump())
        run = await _finish(client, run_id, case.limits.max_wall_seconds + 60, harness,
                            duplicate=case.harness.duplicate_decision)
        observed = await _observe(client, run, harness)
    except RunnerError as exc:
        observed = Observed(run_id=None, status="not_run")
        result["error"] = str(exc)
    finally:
        await _clear_scripts(keys)
    result.update(run_id=observed.run_id, status=observed.status, status_reason=observed.status_reason,
                  cost_usd=observed.cost_usd, tokens=observed.tokens, wall_seconds=round(observed.wall_seconds, 2),
                  cassette_misses=sum(1 for e in observed.events if e.type == "cassette_miss"),
                  cassette_keys=[c.cassette_key for c in observed.model_calls],
                  models=sorted({c.model for c in observed.model_calls}), limits=case.limits.model_dump(),
                  fallback_calls=sum(c.fell_back for c in observed.model_calls),
                  fallback_cost_usd=round(sum(c.cost_usd for c in observed.model_calls if c.fell_back), 6),
                  review_loops=sum(1 for h in observed.handoffs
                                   if h.contract == "ReviewVerdict" and h.payload.get("verdict") == "reject"),
                  evaluators=[evaluate(case, observed).model_dump() for evaluate in EVALUATORS],
                  judge=await _judge(case, observed, mode) if use_judge else None)
    if observed.run_id and observed.status_reason in STALL_REASONS:
        result["timeline"] = await _timeline(client, observed.run_id)
    return result


async def cleanup(steps: list[Callable[[], Awaitable[Any]]]) -> None:
    """Run every step even when an earlier one fails, then raise the first failure."""
    # ISS-114: one exception in the runner's finally block (e.g. restoring a variant) skipped the steps after it,
    # leaving the provider sandbox on a case's fixture and platform_test on the last case's data. Root cause:
    # the resets ran in sequence with no isolation. Each step now runs on its own; the first error is re-raised.
    first: BaseException | None = None
    for step in steps:
        try:
            await step()
        except Exception as exc:  # noqa: BLE001 - every reset must run; the first failure is raised below
            first = first or exc
    if first is not None:
        raise first


def select_cases(split: str, ids: str | None) -> list[EvalCase]:
    cases = load_cases(split)
    if not ids:
        return cases
    wanted = [i.strip() for i in ids.split(",") if i.strip()]
    unknown = sorted(set(wanted) - {c.id for c in cases})
    if unknown:
        raise RunnerError(f"unknown Eval Case ids in split {split}: {unknown}")
    return [c for c in cases if c.id in wanted]


async def resolve_demo_targets(client: httpx.AsyncClient, targets: str) -> list[tuple[str, str]]:
    """Parse `kind:name,...` and check each target exists, so a wrong name stops the runner up front."""
    # ISS-051: DEMO_TARGETS named the template id `decline-triage` instead of the Workflow's name, and a
    # missing target was only reported as "skipped", so `make eval-record` recorded no Workflow demo
    # without anyone noticing. Root cause: targets were resolved lazily and a miss was not an error.
    # Every target is now resolved before any case runs, and a missing one is a RunnerError (exit 2).
    resolved = []
    for target in [t.strip() for t in targets.split(",") if t.strip()]:
        kind, _, name = target.partition(":")
        if kind not in ("agent", "workflow") or not name:
            raise RunnerError(f"demo target {target!r} is not agent:<name> or workflow:<name>")
        await _target_id(client, kind, name)
        resolved.append((kind, name))
    return resolved


async def run_demo(client: httpx.AsyncClient, targets: list[tuple[str, str]]) -> list[str]:
    """Run the flagship targets once on the default seed with the UI's default input ({}), so a stack
    without a key can replay them (`make run` + Cassettes from `make eval-record`)."""
    lines = []
    await seed.main(reset=True)
    for kind, name in targets:
        run_id = await _start(client, kind, name, {})
        run = await _finish(client, run_id, 600)
        lines.append(f"demo {kind}:{name}: Run {run_id} {run['status']}")
    return lines


async def _store(label: str, split: str, mode: str, summary: dict[str, Any], cases: list[dict[str, Any]]) -> None:
    async with session_scope() as s:
        s.add(EvalRun(label=label, split=split, mode=mode, summary=summary, results=cases))


def _args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="python -m evals.runner")
    parser.add_argument("--mode", choices=["replay", "live", "scripted"], default="replay")
    parser.add_argument("--split", choices=["dev", "test", "all"], default="all")
    parser.add_argument("--cases", default=None, help="comma-separated case ids (default: every case in the split)")
    parser.add_argument("--prompts", default="v1", help="prompt set in seeds/prompts/ (v1 is the seeded baseline)")
    parser.add_argument("--model", default=None, help="run every case Agent on this model (e.g. claude-sonnet-5-5)")
    parser.add_argument("--no-judge", dest="judge", action="store_false", help="skip the rubric judge")
    parser.add_argument("--label", default=None, help="report name (default <mode>-<split>)")
    parser.add_argument("--out", type=Path, default=None,
                        help=f"report folder (default {REPORTS_DIR.name}/, or {REPORTS_DIR.name}/_smoke/ when scripted)")
    parser.add_argument("--gate", action="store_true", help="exit 1 when the PRD targets are missed")
    parser.add_argument("--demo", action="store_true", help="also run the demo targets once (records them in live)")
    parser.add_argument("--demo-targets", default=DEMO_TARGETS)
    return parser.parse_args(argv)


async def _run(args: argparse.Namespace) -> int:
    if args.gate and args.mode == "scripted":
        raise RunnerError("--gate measures model results; scripted runs only prove the harness and can't be gated "
                          "(use make eval-gate, which replays recorded Cassettes)")
    label = args.label or f"{args.mode}-{args.split}"
    out = args.out or (SMOKE_DIR if args.mode == "scripted" else REPORTS_DIR)
    settings = get_settings()

    async with httpx.AsyncClient(base_url=settings.api_url, timeout=30, headers={"X-User": EVAL_USER}) as client:
        await _preflight(client, args.mode)
        cases = select_cases(args.split, args.cases)
        variants.prompt_set(args.prompts)  # an unknown prompt set stops the runner before anything changes
        if args.judge and args.model == settings.judge_model:
            raise RunnerError(f"--model {args.model} is the judge's model; the judge must grade another model "
                              "(use --no-judge, or another JUDGE_MODEL)")
        demo_targets = await resolve_demo_targets(client, args.demo_targets) if args.demo else []
        results = []
        await _stop_active_runs(client)  # no Run may start on a half-applied variant
        targets = await variants.target_agents(sorted({(c.target.kind, c.target.name) for c in cases}))
        applied = await variants.apply(args.prompts, args.model, targets)
        try:
            for case in cases:
                print(f"case {case.id} ...", flush=True)
                results.append(await run_case(client, case, args.mode, use_judge=args.judge))
        finally:
            await cleanup([lambda: _stop_active_runs(client), lambda: variants.restore(applied),
                           lambda: _plant_status(None), lambda: seed.main(reset=True)])  # leave the demo data
        demo = await run_demo(client, demo_targets) if args.demo else []

    summary = report.summarise(results, mode=args.mode, split=args.split,
                               dataset_version=dataset_version(args.split), prompts=args.prompts,
                               model_override=args.model, labels=judge.load_labels())
    json_path, md_path = report.write(out, label, summary, results)
    if summary["is_model_result"]:
        await _store(label, args.split, args.mode, summary, results)
    print(f"{summary['cases']} cases: deterministic {summary['deterministic_pass_rate']:.0%}, "
          f"end-to-end {summary['e2e_success']:.0%}, cassette misses {summary['cassette_misses']}")
    if not summary["is_model_result"]:
        print(report.SCRIPTED_BANNER)
    print(f"report: {md_path} and {json_path}")
    for line in demo:
        print(line)

    not_run = [r for r in results if r["status"] == "not_run"]
    if not_run:
        for r in not_run:
            print(f"eval runner: case {r['id']} did not run: {r['error']}", file=sys.stderr)
        return 2
    failures = report.gate_failures(summary)
    if args.mode == "replay" and summary["cassette_misses"]:
        print(f"eval runner: {failures[0]}", file=sys.stderr)
        return 3
    if args.gate and failures:
        for f in failures:
            print(f"eval gate: {f}", file=sys.stderr)
        return 1
    return 0


async def main(argv: list[str] | None = None) -> int:
    args = _args(argv)
    try:
        return await _run(args)
    except (RunnerError, ValidationError, ValueError) as exc:
        print(f"eval runner: {exc}", file=sys.stderr)
        return 2
    except Exception as exc:  # noqa: BLE001 - any other failure is "could not run", in one line
        print(f"eval runner: could not run: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
