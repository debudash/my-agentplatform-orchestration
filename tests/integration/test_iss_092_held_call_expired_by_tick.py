"""ISS-092: a held tool call expired by the approval-expiry tick must still tell the Agent "no decision".

Found by: the S6b full run, where the undecided-call test got "this call was expired" because the worker's expiry
tick reached the action before the tool's own deadline.
"""

import asyncio
import uuid

import httpx
from sqlalchemy import update

from tests.conftest import wait_for_run
from tests.integration.test_s6b_interaction_rules import _held_call, _query_call, _start
from yuno.db.models import ProposedAction
from yuno.db.session import session_scope


async def test_iss_092_tick_expired_call_reports_no_decision(api: httpx.AsyncClient) -> None:
    run_id = await _start(api, {"result": "nobody answered"})
    action = await _held_call(api, run_id)
    await asyncio.sleep(2)
    async with session_scope() as s:  # what the approval_expiry tick does to a pending action past expires_at
        await s.execute(update(ProposedAction).where(ProposedAction.id == uuid.UUID(action["id"]))
                        .values(status="expired"))

    run = await wait_for_run(api, run_id, timeout=180)
    call = _query_call(run)
    assert call["error_code"] == "NOT_APPROVED"
    assert "no decision within" in call["result"]["error"]["message"], call["result"]
