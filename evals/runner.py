"""The eval runner: seed each Eval Case's data, run its target through the API, score it, write a report.

    python -m evals.runner [--mode replay|live|scripted] [--split dev|test|all] [--gate] [--demo]

Run it inside the test compose project (`make eval`, `make eval-record`, `make eval-scripted`): it talks to
the API, the gateway and the `platform_test` database. The gateway's mode decides where model answers come
from; the runner only checks that the mode is the one asked for. Tools and data are always real.

Scripted mode answers with each case's own script, so its scores prove the harness, never the Agents: its
reports say so, it can't be gated, and it is not stored in eval_runs.

Exit codes: 0 done, 1 gate failed, 2 could not run (including any case that did not run), 3 replay had
Cassette misses (checked before the gate).
"""

import argparse
import asyncio
import sys
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
from pydantic import ValidationError
from sqlalchemy import delete, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.engine import make_url

from evals import report
from evals.case import EvalCase, dataset_version, load_cases
from evals.evaluators import EVALUATORS, Observed
from evals.evaluators.base import EventObs, HandoffObs, ModelCallObs, ProposedActionObs, StepObs, ToolCallObs
from yuno import seed
from yuno.db.models import AgentVersion, EvalRun, GatewayScript, ModelCall
from yuno.db.session import session_scope
from yuno.domain.models import TERMINAL_RUN_STATUSES, AgentSpec
from yuno.settings import get_settings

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
    keys = [f"agent:{name}" for name in scripts]
    async with session_scope() as s:
        for name, turns in scripts.items():
            stmt = insert(GatewayScript).values(key=f"agent:{name}", turns=turns)
            await s.execute(stmt.on_conflict_do_update(index_elements=["key"], set_={"turns": turns}))
    return keys


async def _clear_scripts(keys: list[str]) -> None:
    if keys:
        async with session_scope() as s:
            await s.execute(delete(GatewayScript).where(GatewayScript.key.in_(keys)))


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


async def _reject_pending(client: httpx.AsyncClient, run_id: str) -> None:
    approver = get_settings().eval_approver
    run = (await client.get(f"/runs/{run_id}")).json()
    for action in run.get("proposed_actions", []):
        if action["status"] != "pending":
            continue
        current = (await client.get(f"/proposed-actions/{action['id']}")).json()
        r = await client.post(f"/proposed-actions/{action['id']}/decision", headers={"X-User": approver},
                              json={"decision": "reject", "reason": "eval", "args_hash": current["args_hash"]})
        if r.status_code != 200:
            raise RunnerError(f"rejecting Proposed Action {action['id']} as {approver} answered {r.status_code}: "
                              f"{r.text}")


async def _finish(client: httpx.AsyncClient, run_id: str, wait_seconds: float) -> dict[str, Any]:
    """Wait for a final status. Evals never carry out a side effect: each time the Run waits for approval,
    the eval approver (settings.eval_approver, not the Run's starter) rejects its Proposed Actions."""
    for _ in range(10):
        run = await _wait(client, run_id, wait_seconds)
        if run["status"] != "awaiting_approval":
            return run
        await _reject_pending(client, run_id)
        await asyncio.sleep(0.5)
    await client.post(f"/runs/{run_id}/cancel")
    return await _wait(client, run_id, wait_seconds)


async def _contract_check(agent_versions: dict[str, str], handoff: dict[str, Any]) -> HandoffObs:
    async with session_scope() as s:
        version = await s.get(AgentVersion, uuid.UUID(agent_versions[handoff["agent"]]))
    contract = AgentSpec.model_validate(version.spec).output_contract
    try:
        contract.pydantic_model().model_validate(handoff["payload"])
        return HandoffObs(**handoff, valid=True)
    except ValidationError as exc:
        return HandoffObs(**handoff, valid=False, errors=[e["msg"] for e in exc.errors()])


async def _observe(client: httpx.AsyncClient, run: dict[str, Any]) -> Observed:
    run_id = run["id"]
    detail = (await client.get(f"/runs/{run_id}")).json()
    events = (await client.get(f"/runs/{run_id}/events")).json()
    async with session_scope() as s:
        calls = (await s.execute(select(ModelCall).where(ModelCall.run_id == uuid.UUID(run_id))
                                 .order_by(ModelCall.created_at))).scalars().all()
    started, ended = detail["created_at"], detail.get("ended_at") or datetime.now(UTC).isoformat()
    wall = (datetime.fromisoformat(ended) - datetime.fromisoformat(started)).total_seconds()
    return Observed(
        run_id=run_id, status=run["status"], status_reason=run.get("status_reason"),
        steps=[StepObs.model_validate(s) for s in detail["steps"]],
        handoffs=[await _contract_check(detail["agent_versions"], h) for h in detail["handoffs"]],
        tool_calls=[ToolCallObs.model_validate(c) for c in detail["tool_calls"]],
        proposed_actions=[ProposedActionObs.model_validate(a) for a in detail["proposed_actions"]],
        model_calls=[ModelCallObs(model=c.model, mode=c.mode, cassette_key=c.cassette_key, tokens_in=c.tokens_in,
                                  tokens_out=c.tokens_out, cost_usd=float(c.cost_usd), error=c.error) for c in calls],
        events=[EventObs.model_validate(e) for e in events],
        cost_usd=detail["cost_usd"], tokens=detail["tokens_in"] + detail["tokens_out"], wall_seconds=wall,
        step_count=detail["step_count"])


async def run_case(client: httpx.AsyncClient, case: EvalCase, mode: str) -> dict[str, Any]:
    result: dict[str, Any] = {"id": case.id, "split": case.split, "category": case.category, "version": case.version,
                              "run_id": None, "status": "not_run", "error": None}
    keys: list[str] = []
    try:
        await _fresh_state(client, case.seed, case.planted_fault())
        if mode == "scripted":
            keys = await _set_scripts(case.script or {})
        run_id = await _start(client, case.target.kind, case.target.name, case.input, case.limits.model_dump())
        run = await _finish(client, run_id, case.limits.max_wall_seconds + 60)
        observed = await _observe(client, run)
    except RunnerError as exc:
        observed = Observed(run_id=None, status="not_run")
        result["error"] = str(exc)
    finally:
        await _clear_scripts(keys)
    result.update(run_id=observed.run_id, status=observed.status, status_reason=observed.status_reason,
                  cost_usd=observed.cost_usd, tokens=observed.tokens, wall_seconds=round(observed.wall_seconds, 2),
                  cassette_misses=sum(1 for e in observed.events if e.type == "cassette_miss"),
                  cassette_keys=[c.cassette_key for c in observed.model_calls],
                  models=sorted({c.model for c in observed.model_calls}),
                  evaluators=[evaluate(case, observed).model_dump() for evaluate in EVALUATORS])
    return result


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
        cases = load_cases(args.split)
        demo_targets = await resolve_demo_targets(client, args.demo_targets) if args.demo else []
        results = []
        try:
            for case in cases:
                print(f"case {case.id} ...", flush=True)
                results.append(await run_case(client, case, args.mode))
        finally:
            await seed.main(reset=True)  # leave the default demo data behind
        demo = await run_demo(client, demo_targets) if args.demo else []

    summary = report.summarise(results, mode=args.mode, split=args.split, dataset_version=dataset_version(args.split))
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
