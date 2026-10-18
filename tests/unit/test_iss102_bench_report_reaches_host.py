"""ISS-102: `make bench` printed its report but `evals/reports/bench.md` never appeared on the host.

Found by: running `make bench` from Git Bash on Windows during S12; the `-v ./evals/reports:/app/evals/reports`
flag's container path was rewritten by MSYS path conversion, so the report went to an unmounted directory.
"""

import re
from pathlib import Path

import yaml

ROOT = Path(__file__).parents[2]


def test_iss102_test_service_mounts_the_eval_reports_directory() -> None:
    compose = yaml.safe_load((ROOT / "compose.yaml").read_text(encoding="utf-8"))
    assert "./evals/reports:/app/evals/reports" in compose["services"]["test"]["volumes"]


def test_iss102_bench_target_passes_no_container_paths_on_the_command_line() -> None:
    makefile = (ROOT / "Makefile").read_text(encoding="utf-8")
    bench = makefile.split("\nbench:", 1)[1].split("\n\n", 1)[0]
    assert not re.search(r"-v \S+:/", bench), bench
