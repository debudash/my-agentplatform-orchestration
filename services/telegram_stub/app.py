"""Telegram Bot API stand-in for tests: records sendMessage/setWebhook calls. Never imports yuno.

GET /_calls lists what was received (the token is not echoed back), DELETE /_calls resets, and
POST /_fail {"chat_id", "times"} makes the next sendMessage calls to that chat fail (delivery-retry tests).
"""

from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

app = FastAPI(title="Telegram stub")
CALLS: list[dict[str, Any]] = []
FAILURES: dict[str, int] = {}


@app.get("/healthz")
async def healthz() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/bot{token}/{method}")
async def bot_method(token: str, method: str, request: Request) -> JSONResponse:
    if ":" not in token:
        return JSONResponse({"ok": False, "error_code": 401, "description": "Unauthorized"}, status_code=401)
    body = await request.json()
    chat = str(body.get("chat_id"))
    if method == "sendMessage" and FAILURES.get(chat, 0) > 0:
        FAILURES[chat] -= 1
        CALLS.append({"method": method, "body": body, "ok": False})
        return JSONResponse({"ok": False, "error_code": 500, "description": "stub failure"}, status_code=500)
    CALLS.append({"method": method, "body": body, "ok": True})
    match method:
        case "sendMessage":
            return JSONResponse({"ok": True, "result": {"message_id": len(CALLS), "chat": {"id": body.get("chat_id")},
                                                        "text": body.get("text")}})
        case "setWebhook":
            return JSONResponse({"ok": True, "result": True, "description": "Webhook was set"})
    return JSONResponse({"ok": False, "error_code": 404, "description": "Not Found"}, status_code=404)


@app.get("/_calls")
async def calls() -> list[dict[str, Any]]:
    return CALLS


@app.post("/_fail")
async def fail(request: Request) -> dict[str, Any]:
    body = await request.json()
    FAILURES[str(body["chat_id"])] = int(body.get("times", 1))
    return {"failing": FAILURES}


@app.delete("/_calls")
async def reset() -> dict[str, int]:
    count = len(CALLS)
    CALLS.clear()
    FAILURES.clear()
    return {"cleared": count}
