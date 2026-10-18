"""ISS-053: per-case isolation must clear Runs, not the platform's own events.

Found by: S4 full `make test` (test_s5_status_never_returns_secrets failed after the eval runner tests:
the worker's run-less `channel_status` event, which GET /channels/status reads, had been truncated).
"""

from pathlib import Path

from sqlalchemy import select

from tests.conftest import unique
from tests.integration.test_s4_eval_runner import _runner
from yuno.db.events import emit
from yuno.db.models import Event
from yuno.db.session import session_scope


async def test_iss053_eval_runner_keeps_events_that_belong_to_no_run(tmp_path: Path) -> None:
    marker = unique("iss053")
    async with session_scope() as s:
        await emit(s, None, "iss053_probe", {"marker": marker})  # run-less, like channel_status
    done = _runner("--mode", "scripted", "--split", "dev", "--cases", "provider-spike-01", "--no-judge", "--out", str(tmp_path))
    assert done.returncode == 0, done.stdout + done.stderr
    async with session_scope() as s:
        kept = (await s.execute(select(Event).where(Event.run_id.is_(None), Event.type == "iss053_probe",
                                                    Event.data["marker"].astext == marker))).scalars().all()
    assert len(kept) == 1, "a platform event with no Run was deleted by the runner's per-case reset"
