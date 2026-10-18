"""ISS-080: aborting a session while a fresh OpenCode process loaded its model provider broke every later Step.

Found by: `make test` in S3. test_iss_003 cancels Runs at once on a just-started stack; afterwards every prompt
answered 500 ("All fibers interrupted without error" in SessionPrompt.getModel) until OpenCode restarted.
Reproduce by hand: restart opencode, abort the first prompt after 0.3 s, then prompt any session: 500.
The worker now finishes one warm-up prompt (answered by the gateway, no model call) before it runs any Step.
"""

import httpx
from sqlalchemy import select

from yuno.db.models import Event, ModelCall


async def test_iss080_worker_warms_the_runtime_before_steps(api: httpx.AsyncClient, db) -> None:  # noqa: ANN001
    warmed = (await db.execute(select(Event).where(Event.type == "runtime_warmup"))).scalars().all()
    assert any(e.data.get("runtime") == "http://opencode:4096" and e.data.get("ok") for e in warmed), warmed
    first_step = (await db.execute(select(Event.created_at).where(Event.type == "step_started")
                                   .order_by(Event.id).limit(1))).scalar()
    if first_step is not None:
        assert min(e.created_at for e in warmed) <= first_step
    # The warm-up never reaches a model or the metering.
    assert not (await db.execute(select(ModelCall).where(ModelCall.purpose == "warmup"))).first()
