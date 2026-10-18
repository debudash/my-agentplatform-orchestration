"""S5: the Telegram channel. Webhooks go to ingress; replies go to the Telegram stub (never the real Telegram)."""

import asyncio
import json
import os
import random
import uuid
from typing import Any

import httpx
from sqlalchemy import text

from tests.conftest import set_script

INGRESS = os.environ.get("YUNO_TEST_INGRESS", "http://ingress:8500")
STUB = os.environ.get("YUNO_TEST_TELEGRAM_STUB", "http://telegram-stub:8600")
SECRET = os.environ.get("YUNO_TEST_WEBHOOK_SECRET", "test-webhook-secret")
RATE_PER_MINUTE = int(os.environ.get("YUNO_TEST_RATE_PER_MINUTE", "5"))
# The test stack allowlists chats 7001-7010; each test uses its own chat so their histories don't mix.
CHAT_AC2_UNKNOWN = 6_660_000 + random.randrange(10_000)
CHAT_AC3, CHAT_AC4, CHAT_AC5, CHAT_REMEMBER, CHAT_RATE = 7001, 7002, 7003, 7004, 7005


def update(chat_id: int, text_: str, update_id: int | None = None) -> dict[str, Any]:
    uid = update_id if update_id is not None else random.randrange(10**9, 2 * 10**9)
    return {"update_id": uid, "message": {"message_id": uid % 100000, "date": 1760000000, "text": text_,
                                          "chat": {"id": chat_id, "type": "private"},
                                          "from": {"id": chat_id, "is_bot": False, "first_name": "Tester"}}}


async def post_webhook(body: dict[str, Any], secret: str | None = SECRET) -> httpx.Response:
    headers = {"X-Telegram-Bot-Api-Secret-Token": secret} if secret is not None else {}
    async with httpx.AsyncClient(timeout=10) as c:
        return await c.post(f"{INGRESS}/telegram/webhook", json=body, headers=headers)


async def stub_messages(chat_id: int | str) -> list[dict[str, Any]]:
    async with httpx.AsyncClient(timeout=10) as c:
        calls = (await c.get(f"{STUB}/_calls")).json()
    return [x["body"] for x in calls if x["method"] == "sendMessage" and str(x["body"].get("chat_id")) == str(chat_id)]


async def scalar(db, sql: str, **params: Any) -> Any:  # noqa: ANN001
    value = (await db.execute(text(sql), params)).scalar()
    await db.commit()
    return value


async def wait_until(probe, timeout: float = 60.0, every: float = 0.5) -> Any:  # noqa: ANN001
    deadline = asyncio.get_running_loop().time() + timeout
    while True:
        value = await probe()
        if value:
            return value
        if asyncio.get_running_loop().time() > deadline:
            raise AssertionError("condition not met in time")
        await asyncio.sleep(every)


async def wait_idle(db) -> None:  # noqa: ANN001
    """Wait until no Run is in flight, so global counters are stable."""
    async def idle() -> bool:
        busy = await scalar(db, "SELECT count(*) FROM runs WHERE status IN ('queued','running')")
        pending = await scalar(db, "SELECT count(*) FROM inbox_updates WHERE NOT processed")
        return busy == 0 and pending == 0
    await wait_until(idle, timeout=90)


def concierge_script(reply: str) -> list[dict[str, Any]]:
    return [
        {"tool": "query_declines", "input": {"window_minutes": 60, "group_by": "provider"}},
        {"tool": "submit_handoff", "input": {"payload": {"reply": reply, "start_triage": False}}},
        {"text": "done"},
    ]


async def test_s5_ac1_bad_secret_rejected_before_storing(db) -> None:  # noqa: ANN001
    before = await scalar(db, "SELECT count(*) FROM inbox_updates")
    body = update(CHAT_AC3, "hello")
    missing = await post_webhook(body, secret=None)
    wrong = await post_webhook(body, secret="not-the-secret")
    assert missing.status_code == 401 and wrong.status_code == 401
    assert await scalar(db, "SELECT count(*) FROM inbox_updates") == before
    assert await scalar(db, "SELECT count(*) FROM inbox_updates WHERE external_id = :e",
                        e=str(body["update_id"])) == 0


async def test_s5_ac2_unknown_chat_refused_without_model_call(db) -> None:  # noqa: ANN001
    await wait_idle(db)
    calls_before = await scalar(db, "SELECT count(*) FROM model_calls")
    chat = CHAT_AC2_UNKNOWN
    for _ in range(2):
        r = await post_webhook(update(chat, "what are decline rates?"))
        assert r.status_code == 200
    refusals = await wait_until(lambda: stub_messages(chat), timeout=10)
    await asyncio.sleep(3)
    refusals = await stub_messages(chat)
    assert [m["text"] for m in refusals] == ["This bot is private."], "one fixed refusal per chat per hour"
    assert await scalar(db, "SELECT count(*) FROM inbox_updates WHERE chat_key = :k", k=f"telegram:{chat}") == 0
    assert await scalar(db, "SELECT count(*) FROM runs WHERE trigger->>'by' = :k", k=f"telegram:{chat}") == 0
    assert await scalar(db, "SELECT count(*) FROM model_calls") == calls_before


async def test_s5_ac3_duplicate_update_one_reply_one_run(db) -> None:  # noqa: ANN001
    await set_script("agent:Concierge", concierge_script("PRV_B is spiking."))
    body = update(CHAT_AC3, "how is PRV_B?")
    for _ in range(3):
        assert (await post_webhook(body)).status_code == 200
    replies = await wait_until(lambda: stub_messages(CHAT_AC3), timeout=90)
    await asyncio.sleep(3)
    replies = await stub_messages(CHAT_AC3)
    assert len(replies) == 1, replies
    assert await scalar(db, "SELECT count(*) FROM inbox_updates WHERE channel='telegram' AND external_id=:e",
                        e=str(body["update_id"])) == 1
    assert await scalar(db, "SELECT count(*) FROM runs WHERE trigger->>'by' = :k", k=f"telegram:{CHAT_AC3}") == 1


async def test_s5_ac4_stored_before_ack_and_processed_after_restart(db) -> None:  # noqa: ANN001
    await set_script("agent:Concierge", concierge_script("All providers look normal."))
    body = update(CHAT_AC4, "status?")
    assert (await post_webhook(body)).status_code == 200
    # Ingress committed before it answered: a separate connection sees the row at once.
    assert await scalar(db, "SELECT count(*) FROM inbox_updates WHERE external_id = :e",
                        e=str(body["update_id"])) == 1

    # An update stored by ingress just before a crash is still unprocessed; the worker picks it up.
    orphan = update(CHAT_AC4, "and now?")
    orphan_id = uuid.uuid4()
    await db.execute(text("""INSERT INTO inbox_updates (id, channel, external_id, chat_key, payload, processed)
                             VALUES (:id, 'telegram', :e, :k, CAST(:p AS jsonb), false)"""),
                     {"id": orphan_id, "e": str(orphan["update_id"]), "k": f"telegram:{CHAT_AC4}",
                      "p": json.dumps(orphan)})
    await db.commit()

    async def processed() -> bool:
        return bool(await scalar(db, "SELECT processed FROM inbox_updates WHERE id = :i", i=orphan_id))
    await wait_until(processed, timeout=90)
    replies = await wait_until(lambda: _two(stub_messages(CHAT_AC4)), timeout=30)
    assert len(replies) == 2


async def _two(coro) -> list | None:  # noqa: ANN001
    items = await coro
    return items if len(items) >= 2 else None


async def test_s5_ac5_chat_agent_answers_with_tools_and_ui_shows_conversation(api, db) -> None:  # noqa: ANN001
    await set_script("agent:Concierge", concierge_script("PRV_B declines are 32% vs 5% baseline."))
    assert (await post_webhook(update(CHAT_AC5, "Is any provider failing?"))).status_code == 200
    replies = await wait_until(lambda: stub_messages(CHAT_AC5), timeout=90)
    assert replies[0]["text"] == "PRV_B declines are 32% vs 5% baseline."

    key = f"telegram:{CHAT_AC5}"
    msgs = (await api.get(f"/channels/conversations/{key}/messages")).json()
    assert [(m["direction"], m["text"]) for m in msgs] == [
        ("in", "Is any provider failing?"), ("out", "PRV_B declines are 32% vs 5% baseline.")]
    run_id = msgs[1]["run_id"]
    run = (await api.get(f"/runs/{run_id}")).json()
    assert run["status"] == "completed" and run["trigger_kind"] == "telegram"
    assert any(c["tool"] == "query_declines" and c["ok"] for c in run["tool_calls"])
    # The inbound text reaches the Agent as untrusted data.
    assert run["input"]["message"]["text"].startswith("<<untrusted:telegram")
    convs = (await api.get("/channels/conversations")).json()
    assert any(c["chat_key"] == key and c["message_count"] == 2 for c in convs)


async def test_s5_ac6_simulator_uses_the_same_inbox(api, db) -> None:  # noqa: ANN001
    await set_script("agent:Concierge", concierge_script("Simulated answer."))
    chat_key = f"sim-{uuid.uuid4().hex[:6]}"
    r = await api.post("/channels/simulator/messages", json={"chat_key": chat_key, "text": "hi from the UI"})
    assert r.status_code == 202, r.text
    key = r.json()["chat_key"]
    assert key == f"simulator:{chat_key}"
    assert await scalar(db, "SELECT count(*) FROM inbox_updates WHERE channel='simulator' AND chat_key=:k",
                        k=key) == 1

    async def answered() -> list | None:
        msgs = (await api.get(f"/channels/conversations/{key}/messages")).json()
        return msgs if any(m["direction"] == "out" for m in msgs) else None
    msgs = await wait_until(answered, timeout=90)
    assert msgs[-1]["text"] == "Simulated answer."
    run = (await api.get(f"/runs/{msgs[-1]['run_id']}")).json()
    assert run["trigger_kind"] == "simulator"


async def test_s5_status_never_returns_secrets(api) -> None:  # noqa: ANN001
    body = (await api.get("/channels/status")).json()
    assert body["telegram"]["configured"] is True and body["telegram"]["allowlist_size"] == 10
    assert body["telegram"]["agent"] == "Concierge"
    assert SECRET not in str(body) and "TEST-token" not in str(body)


async def test_s5_remember_saves_an_agent_fact(api, db) -> None:  # noqa: ANN001
    fact = f"PRV_C maintenance window is Sunday {uuid.uuid4().hex[:4]}"
    assert (await post_webhook(update(CHAT_REMEMBER, f"/remember {fact}"))).status_code == 200
    replies = await wait_until(lambda: stub_messages(CHAT_REMEMBER), timeout=30)
    assert replies[0]["text"] == "Saved."
    row = (await db.execute(text("""SELECT m.scope, m.status, m.source, a.name FROM memories m
                                    JOIN agents a ON a.id = m.agent_id WHERE m.fact = :f"""), {"f": fact})).one()
    await db.commit()
    assert tuple(row) == ("agent", "active", f"human:telegram:{CHAT_REMEMBER}", "Concierge")


async def test_s5_allowlisted_chat_is_rate_limited(db) -> None:  # noqa: ANN001
    await set_script("agent:Concierge", concierge_script("ok"))
    ids = [random.randrange(3 * 10**9, 4 * 10**9) for _ in range(RATE_PER_MINUTE + 2)]
    for uid in ids:
        assert (await post_webhook(update(CHAT_RATE, "spam", update_id=uid))).status_code == 200
    stored = await scalar(db, "SELECT count(*) FROM inbox_updates WHERE chat_key = :k", k=f"telegram:{CHAT_RATE}")
    assert stored == RATE_PER_MINUTE
    assert await scalar(db, "SELECT count(*) FROM events WHERE type = 'channel_rate_limited' "
                            "AND data->>'chat_key' = :k", k=f"telegram:{CHAT_RATE}") == 2
