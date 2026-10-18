"""Telegram Bot API stand-in for tests: records sendMessage/setWebhook calls. Never imports yuno.

GET /_calls lists what was received (the token is not echoed back), DELETE /_calls resets.
"""

from typing import Any

from fastapi import FastAPI, Request

app = FastAPI(title="Telegram stub")
CALLS: list[dict[str, Any]] = []


@app.get("/healthz")
async def healthz() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/bot{token}/{method}")
async def bot_method(token: str, method: str, request: Request) -> dict[str, Any]:
    if ":" not in token:
        return {"ok": False, "error_code": 401, "description": "Unauthorized"}
    body = await request.json()
    CALLS.append({"method": method, "body": body})
    match method:
        case "sendMessage":
            return {"ok": True, "result": {"message_id": len(CALLS), "chat": {"id": body.get("chat_id")},
                                           "text": body.get("text")}}
        case "setWebhook":
            return {"ok": True, "result": True, "description": "Webhook was set"}
    return {"ok": False, "error_code": 404, "description": "Not Found"}


@app.get("/_calls")
async def calls() -> list[dict[str, Any]]:
    return CALLS


@app.delete("/_calls")
async def reset() -> dict[str, int]:
    count = len(CALLS)
    CALLS.clear()
    return {"cleared": count}
