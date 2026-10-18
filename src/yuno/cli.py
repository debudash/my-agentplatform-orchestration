"""`yuno <command>`: one image, a start command per service."""

import argparse
import asyncio
import json
import subprocess  # noqa: S404
import sys
from pathlib import Path

import uvicorn


def _serve(app: str, port: int, service: str, factory: bool = False) -> None:
    import importlib

    from yuno.observability import tracing
    from yuno.observability.logging import setup_logging

    # JSON from the first line: uvicorn's start-up lines go through the same redacting handler (log_config=None).
    setup_logging(service)
    # ISS-101: the API, gateway and ingress modules installed tracing when imported, so any importing process (the
    # test runner) had its httpx instrumented and its own traceparent replaced. The service's entry point installs
    # it now, here, before uvicorn starts the app; a factory app (tools) installs it in its factory.
    target: object = app
    if not factory:
        module, attr = app.split(":")
        target = getattr(importlib.import_module(module), attr)
        tracing.setup_tracing(service, target)
    uvicorn.run(target, host="0.0.0.0", port=port, factory=factory, log_config=None, proxy_headers=True)  # noqa: S104


def main() -> None:
    parser = argparse.ArgumentParser(prog="yuno")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("api")
    w = sub.add_parser("worker")
    w.add_argument("--concurrency", type=int, default=None, help="default: WORKER_CONCURRENCY (4)")
    sub.add_parser("gateway")
    sub.add_parser("tools")
    sub.add_parser("sandbox-tools")
    sub.add_parser("ingress")
    sub.add_parser("migrate")
    seed = sub.add_parser("seed")
    seed.add_argument("--reset", action="store_true")
    o = sub.add_parser("export-openapi")
    o.add_argument("path", nargs="?", default="docs/openapi.json")
    args = parser.parse_args()

    match args.cmd:
        case "api":
            _serve("yuno.api.app:app", 8000, "api")
        case "worker":
            from yuno.orchestrator.worker import main as worker_main
            from yuno.settings import get_settings

            asyncio.run(worker_main(args.concurrency or get_settings().worker_concurrency))
        case "gateway":
            _serve("yuno.gateway.app:app", 8200, "gateway")
        case "tools":
            _serve("yuno.tools.server:create_app", 8100, "tools", factory=True)
        case "sandbox-tools":  # S11: the only MCP server the sandbox reaches (A26)
            _serve("yuno.tools.sandbox_server:create_app", 8110, "sandbox-tools", factory=True)
        case "ingress":
            _serve("yuno.channels.ingress:app", 8500, "ingress")
        case "migrate":
            ini = Path(__file__).parent / "db" / "alembic.ini"
            sys.exit(subprocess.call([sys.executable, "-m", "alembic", "-c", str(ini), "upgrade", "head"]))  # noqa: S603
        case "seed":
            from yuno.seed import main as seed_main

            asyncio.run(seed_main(reset=args.reset))
        case "export-openapi":
            from yuno.api.app import app

            Path(args.path).write_text(json.dumps(app.openapi(), indent=1), encoding="utf-8")
            print(f"wrote {args.path}")


if __name__ == "__main__":
    main()
