"""ISS-051: a demo target that doesn't exist must stop the runner, not be skipped.

Found by: S4 /code-review (DEMO_TARGETS named the template id `decline-triage`, not the Workflow's name, so
`make eval-record --demo` silently recorded no Workflow demo).
"""

from pathlib import Path

from tests.integration.test_s4_eval_runner import _runner


def test_iss051_unknown_demo_target_fails_loudly_before_any_case(tmp_path: Path) -> None:
    done = _runner("--mode", "scripted", "--split", "dev", "--out", str(tmp_path), "--demo",
                   "--demo-targets", "workflow:decline-triage,agent:Probe")
    assert done.returncode == 2, done.stdout + done.stderr
    assert "unknown workflow 'decline-triage'" in done.stderr
    assert "Traceback" not in done.stderr
    assert "case " not in done.stdout, "targets must be resolved before any case runs"


def test_iss051_default_demo_targets_exist_in_the_seed() -> None:
    from evals.runner import DEMO_TARGETS

    from yuno.seed import load_yaml

    names = {"workflow": {w["name"] for w in load_yaml("workflows.yaml")},
             "agent": {a["name"] for a in load_yaml("agents.yaml")}}
    for target in DEMO_TARGETS.split(","):
        kind, name = target.split(":", 1)
        assert name in names[kind], f"demo target {target} is not seeded"
