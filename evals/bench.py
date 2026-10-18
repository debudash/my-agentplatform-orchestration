"""`make bench`: latency of the status endpoints under concurrent load (S12-AC4, target p95 < 500 ms).

Seeds Runs when there are too few (an Agent scripted to finish at once, so this needs the scripted gateway the
test project runs), then has `--concurrency` clients issue GETs round-robin over the status endpoints for
`--duration` seconds. Writes a Markdown report and exits non-zero if any endpoint's p95 reaches the threshold
or any request failed.

    python -m evals.bench --base http://api:8000 [--duration 30] [--concurrency 20] [--report PATH]
"""

import argparse
import asyncio
import math
import platform
import random
import sys
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path

import httpx

ENDPOINTS = ["/runs", "/runs/{id}", "/runs/{id}/events", "/ops/summary", "/readyz"]
BASELINE = "/healthz"  # no database, no work: shows what the host and network alone cost; reported, not judged
PATHS = [*ENDPOINTS, BASELINE]
HEADERS = {"X-User": "ana"}


def percentile(samples: list[float], p: float) -> float:
    """Nearest-rank percentile of `samples` (p in 0..100)."""
    ordered = sorted(samples)
    return ordered[max(0, math.ceil(p / 100 * len(ordered)) - 1)]


async def _script(agent: str) -> None:
    """Script the seed Agent to hand off at once (scripted gateway mode); skipped where the DB isn't reachable."""
    from sqlalchemy.dialects.postgresql import insert

    from yuno.db.models import GatewayScript
    from yuno.db.session import session_scope

    turns = [{"tool": "submit_handoff", "input": {"payload": {"result": "bench seed"}}}, {"text": "done"}]
    async with session_scope() as s:
        stmt = insert(GatewayScript).values(key=f"agent:{agent}", turns=turns)
        await s.execute(stmt.on_conflict_do_update(index_elements=["key"], set_={"turns": turns}))


async def seed(client: httpx.AsyncClient, want: int) -> list[str]:
    runs = (await client.get("/runs", params={"limit": 200})).json()
    if len(runs) >= want:
        return [r["id"] for r in runs]
    name = f"bench-seed-{uuid.uuid4().hex[:8]}"
    agent = (await client.post("/agents", json={"name": name, "tools": []})).json()
    try:
        await _script(name)
    except Exception as exc:  # noqa: BLE001 - seeding against a stack without DB access still measures reads
        print(f"could not script the seed Agent ({type(exc).__name__}); its Runs may fail, which is fine here")
    created = [(await client.post("/runs", json={"agent_id": agent["id"]})).json()["id"]
               for _ in range(want - len(runs))]
    deadline = time.monotonic() + 180
    while time.monotonic() < deadline:  # let the worker finish them, so the load is on reads only
        statuses = {(await client.get(f"/runs/{rid}")).json()["status"] for rid in created}
        if not statuses & {"queued", "running"}:
            break
        await asyncio.sleep(1)
    return [r["id"] for r in runs] + created


async def _client_loop(client: httpx.AsyncClient, run_ids: list[str], deadline: float, offset: int,
                       samples: dict[str, list[float]], errors: dict[str, int]) -> None:
    i = offset
    while time.monotonic() < deadline:
        endpoint = PATHS[i % len(PATHS)]
        i += 1
        path = endpoint.replace("{id}", random.choice(run_ids))
        started = time.perf_counter()
        try:
            r = await client.get(path)
            ok = r.status_code == 200
        except httpx.HTTPError:
            ok = False
        samples[endpoint].append((time.perf_counter() - started) * 1000)
        if not ok:
            errors[endpoint] += 1


async def bench(base: str, duration: float, concurrency: int, seed_runs: int) -> tuple[dict, dict, float]:
    limits = httpx.Limits(max_connections=concurrency, max_keepalive_connections=concurrency)
    async with httpx.AsyncClient(base_url=base, headers=HEADERS, timeout=30, limits=limits) as client:
        run_ids = await seed(client, seed_runs)
        samples: dict[str, list[float]] = {e: [] for e in PATHS}
        errors = dict.fromkeys(PATHS, 0)
        started = time.monotonic()
        deadline = started + duration
        await asyncio.gather(*(_client_loop(client, run_ids, deadline, n, samples, errors)
                               for n in range(concurrency)))
        return samples, errors, time.monotonic() - started


def report(samples: dict[str, list[float]], errors: dict[str, int], elapsed: float, args: argparse.Namespace) -> bool:
    rows, passed = [], True
    for endpoint in PATHS:
        s = samples[endpoint]
        if not s:
            rows.append(f"| {endpoint} | 0 | 0 | - | - | - | FAIL |")
            passed = False
            continue
        p50, p95, p99 = (percentile(s, p) for p in (50, 95, 99))
        ok = p95 < args.threshold_ms and errors[endpoint] == 0
        if endpoint == BASELINE:
            rows.append(f"| {endpoint} (baseline) | {len(s)} | {errors[endpoint]} | {p50:.1f} | {p95:.1f} | {p99:.1f} | - |")
            continue
        passed &= ok
        rows.append(f"| {endpoint} | {len(s)} | {errors[endpoint]} | {p50:.1f} | {p95:.1f} | {p99:.1f} | "
                    f"{'PASS' if ok else 'FAIL'} |")
    total = sum(len(s) for s in samples.values())
    text = "\n".join([
        "# Status endpoint bench",
        "",
        f"{datetime.now(UTC):%Y-%m-%d %H:%M} UTC against `{args.base}`: {args.concurrency} concurrent clients for "
        f"{elapsed:.0f} s, {total} requests ({total / elapsed:.0f}/s). Target: p95 < {args.threshold_ms:g} ms "
        f"for every endpoint, no errors. Host: {platform.system()} {platform.machine()}, client in the same "
        "compose network.",
        "",
        "| endpoint | requests | errors | p50 ms | p95 ms | p99 ms | result |",
        "|---|---|---|---|---|---|---|",
        *rows,
        "",
        f"Overall: **{'PASS' if passed else 'FAIL'}**",
        "",
    ])
    path = Path(args.report)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    print(text)
    return passed


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m evals.bench")
    parser.add_argument("--base", default="http://api:8000")
    parser.add_argument("--duration", type=float, default=30.0, help="seconds of load")
    parser.add_argument("--concurrency", type=int, default=20)
    parser.add_argument("--seed-runs", type=int, default=5, help="create Runs until at least this many exist")
    parser.add_argument("--threshold-ms", type=float, default=500.0)
    parser.add_argument("--report", default="evals/reports/bench.md")
    args = parser.parse_args()
    samples, errors, elapsed = asyncio.run(bench(args.base, args.duration, args.concurrency, args.seed_runs))
    sys.exit(0 if report(samples, errors, elapsed, args) else 1)


if __name__ == "__main__":
    main()
