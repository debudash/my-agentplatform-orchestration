"""ISS-101: importing the API, gateway or ingress module installed tracing in the importing process.

Found by: the full `make test` run, where S12-AC1 failed because the test process's own httpx had been
instrumented by an import and replaced the test's `traceparent` header with one from a new trace.
"""

import subprocess
import sys

import pytest

CHECK = """
import importlib, sys
importlib.import_module(sys.argv[1])
from opentelemetry import trace
import httpx
assert type(trace.get_tracer_provider()).__name__ == "ProxyTracerProvider", trace.get_tracer_provider()
assert not getattr(httpx.AsyncClient, "_is_instrumented_by_opentelemetry", False)
"""


@pytest.mark.parametrize("module", ["yuno.api.app", "yuno.gateway.app", "yuno.channels.ingress"])
def test_iss101_importing_a_service_module_does_not_install_tracing(module: str) -> None:
    proc = subprocess.run([sys.executable, "-c", CHECK, module], capture_output=True, text=True, timeout=120)
    assert proc.returncode == 0, proc.stderr[-2000:]
