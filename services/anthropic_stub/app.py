"""Anthropic Messages API stand-in for tests of the gateway's live mode. Never imports yuno.

POST /v1/messages answers deterministically: a tool_use for the first tool offered when the last message
is not a tool result, otherwise end_turn text. JSON or SSE, as the request asks. Every request's headers
and body are kept so a test can prove the gateway sends the key upstream: GET /_received lists them and
DELETE /_received resets.
"""

import hashlib
import json
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response

app = FastAPI(title="Anthropic stub")
RECEIVED: list[dict[str, Any]] = []


@app.get("/healthz")
async def healthz() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/_received")
async def received() -> list[dict[str, Any]]:
    return RECEIVED


@app.delete("/_received")
async def reset() -> dict[str, bool]:
    RECEIVED.clear()
    return {"ok": True}


def _answered_tool(messages: list[dict[str, Any]]) -> bool:
    content = messages[-1].get("content") if messages else None
    return isinstance(content, list) and any(b.get("type") == "tool_result" for b in content)


def _message(body: dict[str, Any]) -> dict[str, Any]:
    digest = hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()
    messages, tools = body.get("messages", []), body.get("tools", [])
    turn = sum(1 for m in messages if m.get("role") == "assistant")
    if tools and not _answered_tool(messages):
        content = [{"type": "tool_use", "id": f"toolu_stub{turn:02d}{digest[:12]}", "name": tools[0]["name"],
                    "input": {}}]
        stop = "tool_use"
    else:
        content = [{"type": "text", "text": f"stub answer {digest[:8]}"}]
        stop = "end_turn"
    return {"id": f"msg_stub{digest[:20]}", "type": "message", "role": "assistant",
            "model": body.get("model", "stub"), "content": content, "stop_reason": stop, "stop_sequence": None,
            "usage": {"input_tokens": len(json.dumps(messages)) // 4 + 10, "output_tokens": 12,
                      "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0}}


def _event(name: str, data: dict[str, Any]) -> str:
    return f"event: {name}\ndata: {json.dumps(data)}\n\n"


def _sse(message: dict[str, Any]) -> str:
    start = dict(message, content=[], stop_reason=None, usage=dict(message["usage"], output_tokens=1))
    out = [_event("message_start", {"type": "message_start", "message": start}), "event: ping\ndata: {\"type\": \"ping\"}\n\n"]
    for i, block in enumerate(message["content"]):
        if block["type"] == "text":
            out.append(_event("content_block_start", {"type": "content_block_start", "index": i,
                                                      "content_block": {"type": "text", "text": ""}}))
            out.append(_event("content_block_delta", {"type": "content_block_delta", "index": i,
                                                      "delta": {"type": "text_delta", "text": block["text"]}}))
        else:
            out.append(_event("content_block_start", {
                "type": "content_block_start", "index": i,
                "content_block": {"type": "tool_use", "id": block["id"], "name": block["name"], "input": {}}}))
            out.append(_event("content_block_delta", {"type": "content_block_delta", "index": i, "delta": {
                "type": "input_json_delta", "partial_json": json.dumps(block["input"])}}))
        out.append(_event("content_block_stop", {"type": "content_block_stop", "index": i}))
    out.append(_event("message_delta", {"type": "message_delta",
                                        "delta": {"stop_reason": message["stop_reason"], "stop_sequence": None},
                                        "usage": {"output_tokens": message["usage"]["output_tokens"]}}))
    out.append(_event("message_stop", {"type": "message_stop"}))
    return "".join(out)


@app.post("/v1/messages")
async def messages(request: Request) -> Response:
    body = await request.json()
    RECEIVED.append({"headers": dict(request.headers), "body": body})
    if not request.headers.get("x-api-key"):
        return JSONResponse({"type": "error", "error": {"type": "authentication_error",
                                                        "message": "x-api-key header is required"}}, status_code=401)
    message = _message(body)
    if body.get("stream"):
        return Response(_sse(message), media_type="text/event-stream")
    return JSONResponse(message)
