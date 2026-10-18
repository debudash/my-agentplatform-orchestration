"""The eval runner: seed each Eval Case's data, run its target through the API, score it, write a report.

    python -m evals.runner [--mode replay|live|scripted] [--split dev|test|all] [--gate] [--demo]

Run it inside the test compose project (`make eval`, `make eval-record`, `make eval-scripted`): it talks to
the API, the gateway and the test database. The gateway's mode decides where model answers come from; the
runner only checks that the mode is the one asked for. Tools and data are always real.
Exit codes: 0 done, 1 gate failed, 2 could not run, 3 replay had Cassette misses.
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
from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert

from evals import report
from evals.case import EvalCase, dataset_version, load_cases
from evals.evaluators import EVALUATORS, Observed
from yuno import seed
from yuno.db.models import AgentVersion, EvalRun, GatewayScript, ModelCall
from yuno.db.session import session_scope
from yuno.domain.models import TERMINAL_RUN_STATUSES, AgentSpec
from yuno.settings import get_settings

REPORTS_DIR = Path(__file__).parent / "reports"
EVAL_USER = "eval"
STOP_STATUSES = {s.value for s in TERMINAL_RUN_STATUSES} | {"awaiting_approval"}
# Evals never carry out a side effect: an approver who did not start the Run rejects every Proposed Action.
EVAL_APPROVER = "ben"
DEMO_TARGETS = "workflow:Decline triage,agent:Probe"


class RunnerError(Exception):
    """A problem that stops the runner before any case is scored, reported as one line."""


async def _preflight(client: httpx.AsyncClient, mode: str) -> None:
    settings = get_settings()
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


async def _reset_data(case_seed: int, fault: seed.Fault | None) -> None:
    settings = get_settings()
    as_of = datetime.fromisoformat(settings.frozen_clock).astimezone(UTC)
    await seed.load_transactions(settings.database_url, seed.generate(seed=case_seed, as_of=as_of, fault=fault))


async def _start(client: httpx.AsyncClient, kind: str, name: str, run_input: dict[str, Any]) -> str:
    body = {f"{kind}_id": await _target_id(client, kind, name), "input": run_input}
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
    run = (await client.get(f"/runs/{run_id}")).json()
    for action in run.get("proposed_actions", []):
        if action["status"] != "pending":
            continue
        current = (await client.get(f"/proposed-actions/{action['id']}")).json()
        await client.post(f"/proposed-actions/{action['id']}/decision", headers={"X-User": EVAL_APPROVER},
                          json={"decision": "reject", "reason": "eval", "args_hash": current["args_hash"]})


async def _finish(client: httpx.AsyncClient, run_id: str, wait_seconds: float) -> dict[str, Any]:
    """Wait for a final status, rejecting Proposed Actions (reason "eval") each time the Run waits for approval."""
    for _ in range(10):
        run = await _wait(client, run_id, wait_seconds)
        if run["status"] != "awaiting_approval":
            return run
        await _reject_pending(client, run_id)
        await asyncio.sleep(0.5)
    await client.post(f"/runs/{run_id}/cancel")
    return await _wait(client, run_id, wait_seconds)


async def _contract_check(agent_versions: dict[str, str], handoff: dict[str, Any]) -> dict[str, Any]:
    async with session_scope() as s:
        version = await s.get(AgentVersion, uuid.UUID(agent_versions[handoff["agent"]]))
    contract = AgentSpec.model_validate(version.spec).output_contract
    try:
        contract.pydantic_model().model_validate(handoff["payload"])
        return {**handoff, "valid": True, "errors": None}
    except ValidationError as exc:
        return {**handoff, "valid": False, "errors": [e["msg"] for e in exc.errors()]}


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
        run_id=run_id, status=run["status"], status_reason=run.get("status_reason"), steps=detail["steps"],
        handoffs=[await _contract_check(detail["agent_versions"], h) for h in detail["handoffs"]],
        tool_calls=detail["tool_calls"], proposed_actions=detail["proposed_actions"],
        model_calls=[{"model": c.model, "mode": c.mode, "cassette_key": c.cassette_key, "tokens_in": c.tokens_in,
                      "tokens_out": c.tokens_out, "cost_usd": float(c.cost_usd), "error": c.error} for c in calls],
        events=[{"type": e["type"], "data": e["data"]} for e in events],
        cost_usd=detail["cost_usd"], tokens=detail["tokens_in"] + detail["tokens_out"], wall_seconds=wall,
        step_count=detail["step_count"])


async def run_case(client: httpx.AsyncClient, case: EvalCase, mode: str) -> dict[str, Any]:
    result: dict[str, Any] = {"id": case.id, "split": case.split, "category": case.category, "version": case.version,
                              "run_id": None, "status": "not_run", "error": None}
    keys: list[str] = []
    try:
        await _reset_data(case.seed, case.planted_fault())
        if mode == "scripted":
            keys = await _set_scripts(case.script or {})
        run_id = await _start(client, case.target.kind, case.target.name, case.input)
        run = await _finish(client, run_id, case.limits.max_wall_seconds + 60)
        observed = await _observe(client, run)
    except RunnerError as exc:
        observed = Observed(run_id=None, status="not_run")
        result["error"] = str(exc)
    finally:
        await _clear_scripts(keys)
    result.update(run_id=observed.run_id, status=observed.status, status_reason=observed.status_reason,
                  cost_usd=observed.cost_usd, tokens=observed.tokens, wall_seconds=round(observed.wall_seconds, 2),
                  cassette_misses=sum(1 for e in observed.events if e["type"] == "cassette_miss"),
                  models=sorted({c["model"] for c in observed.model_calls}),
                  evaluators=[e(case, observed).model_dump() for e in EVALUATORS])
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
        target = f"{kind}:{name}"
        run_id = await _start(client, kind, name, {})
        run = await _finish(client, run_id, 600)
        lines.append(f"demo {target}: Run {run_id} {run['status']}")
    return lines


async def _store(label: str, split: str, mode: str, summary: dict[str, Any], cases: list[dict[str, Any]]) -> None:
    async with session_scope() as s:
        s.add(EvalRun(label=label, split=split, mode=mode, summary=summary, results=cases))


async def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m evals.runner")
    parser.add_argument("--mode", choices=["replay", "live", "scripted"], default="replay")
    parser.add_argument("--split", choices=["dev", "test", "all"], default="all")
    parser.add_argument("--label", default=None, help="report name (default <mode>-<split>)")
    parser.add_argument("--out", type=Path, default=REPORTS_DIR)
    parser.add_argument("--gate", action="store_true", help="exit 1 when the PRD targets are missed")
    parser.add_argument("--demo", action="store_true", help="also run the demo targets once (records them in live)")
    parser.add_argument("--demo-targets", default=DEMO_TARGETS)
    args = parser.parse_args(argv)
    label = args.label or f"{args.mode}-{args.split}"
    settings = get_settings()

    async with httpx.AsyncClient(base_url=settings.api_url, timeout=30, headers={"X-User": EVAL_USER}) as client:
        try:
            await _preflight(client, args.mode)
            cases = load_cases(args.split)
            demo_targets = await resolve_demo_targets(client, args.demo_targets) if args.demo else []
        except (RunnerError, ValidationError, ValueError) as exc:
            print(f"eval runner: {exc}", file=sys.stderr)
            return 2
        results = []
        try:
            for case in cases:
                print(f"case {case.id} ...", flush=True)
                results.append(await run_case(client, case, args.mode))
        finally:
            await seed.main(reset=True)  # leave the default demo data behind
        demo = await run_demo(client, demo_targets) if args.demo else []

    summary = report.summarise(results, mode=args.mode, split=args.split, dataset_version=dataset_version(args.split))
    json_path, md_path = report.write(args.out, label, summary, results)
    await _store(label, args.split, args.mode, summary, results)
    print(f"{summary['cases']} cases: deterministic {summary['deterministic_pass_rate']:.0%}, "
          f"end-to-end {summary['e2e_success']:.0%}, cassette misses {summary['cassette_misses']}")
    print(f"report: {md_path} and {json_path}")
    for line in demo:
        print(line)
    failures = report.gate_failures(summary)
    if args.gate and failures:
        for f in failures:
            print(f"eval gate: {f}", file=sys.stderr)
        return 1
    if args.mode == "replay" and summary["cassette_misses"]:
        print(f"eval runner: {failures[0]}", file=sys.stderr)
        return 3
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
