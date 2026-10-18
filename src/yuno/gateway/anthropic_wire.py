"""Building and parsing the Anthropic Messages API wire format (JSON and SSE)."""

import json
import uuid
from dataclasses import dataclass, field
from typing import Any


@dataclass
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read: int = 0
    cache_write: int = 0
    stop_reason: str | None = None
    model: str | None = None
    content_types: list[str] = field(default_factory=list)


def _event(name: str, data: dict[str, Any]) -> str:
    return f"event: {name}\ndata: {json.dumps(data, separators=(',', ':'))}\n\n"


def message_json(model: str, content: list[dict[str, Any]], stop_reason: str,
                 input_tokens: int, output_tokens: int) -> dict[str, Any]:
    return {
        "id": f"msg_{uuid.uuid4().hex[:24]}", "type": "message", "role": "assistant", "model": model,
        "content": content, "stop_reason": stop_reason, "stop_sequence": None,
        "usage": {"input_tokens": input_tokens, "output_tokens": output_tokens,
                  "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0},
    }


def message_sse(message: dict[str, Any]) -> str:
    """Render a complete message as the SSE event sequence a streaming client expects."""
    start = dict(message, content=[], stop_reason=None,
                 usage=dict(message["usage"], output_tokens=1))
    out = [_event("message_start", {"type": "message_start", "message": start})]
    for i, block in enumerate(message["content"]):
        if block["type"] == "text":
            out.append(_event("content_block_start", {"type": "content_block_start", "index": i,
                                                      "content_block": {"type": "text", "text": ""}}))
            out.append(_event("content_block_delta", {"type": "content_block_delta", "index": i,
                                                      "delta": {"type": "text_delta", "text": block["text"]}}))
        elif block["type"] == "tool_use":
            out.append(_event("content_block_start", {
                "type": "content_block_start", "index": i,
                "content_block": {"type": "tool_use", "id": block["id"], "name": block["name"], "input": {}}}))
            out.append(_event("content_block_delta", {
                "type": "content_block_delta", "index": i,
                "delta": {"type": "input_json_delta", "partial_json": json.dumps(block["input"])}}))
        out.append(_event("content_block_stop", {"type": "content_block_stop", "index": i}))
    out.append(_event("message_delta", {"type": "message_delta",
                                        "delta": {"stop_reason": message["stop_reason"], "stop_sequence": None},
                                        "usage": {"output_tokens": message["usage"]["output_tokens"]}}))
    out.append(_event("message_stop", {"type": "message_stop"}))
    return "".join(out)


def parse_sse_usage(raw: str) -> Usage:
    usage = Usage()
    for line in raw.splitlines():
        if not line.startswith("data:"):
            continue
        try:
            data = json.loads(line[5:].strip())
        except json.JSONDecodeError:
            continue
        kind = data.get("type")
        if kind == "message_start":
            msg = data.get("message", {})
            u = msg.get("usage", {})
            usage.model = msg.get("model")
            usage.input_tokens = u.get("input_tokens", 0) or 0
            usage.cache_read = u.get("cache_read_input_tokens", 0) or 0
            usage.cache_write = u.get("cache_creation_input_tokens", 0) or 0
        elif kind == "content_block_start":
            usage.content_types.append(data.get("content_block", {}).get("type", "?"))
        elif kind == "message_delta":
            usage.stop_reason = data.get("delta", {}).get("stop_reason") or usage.stop_reason
            usage.output_tokens = data.get("usage", {}).get("output_tokens", usage.output_tokens) or 0
    return usage


def sse_message(raw: str) -> dict[str, Any]:
    """Assemble the complete message a streamed response describes (text and tool_use blocks)."""
    message: dict[str, Any] = {}
    blocks: dict[int, dict[str, Any]] = {}
    partial: dict[int, str] = {}
    for line in raw.splitlines():
        if not line.startswith("data:"):
            continue
        try:
            data = json.loads(line[5:].strip())
        except json.JSONDecodeError:
            continue
        kind, index = data.get("type"), data.get("index", 0)
        if kind == "message_start":
            message = dict(data.get("message", {}))
            message["usage"] = dict(message.get("usage", {}))
        elif kind == "content_block_start":
            blocks[index] = dict(data.get("content_block", {}))
        elif kind == "content_block_delta":
            delta = data.get("delta", {})
            if delta.get("type") == "text_delta":
                blocks[index]["text"] = blocks[index].get("text", "") + delta.get("text", "")
            elif delta.get("type") == "input_json_delta":
                partial[index] = partial.get(index, "") + delta.get("partial_json", "")
            elif delta.get("type") == "thinking_delta":
                blocks[index]["thinking"] = blocks[index].get("thinking", "") + delta.get("thinking", "")
            elif delta.get("type") == "signature_delta":
                blocks[index]["signature"] = delta.get("signature", "")
        elif kind == "message_delta":
            message.update({k: v for k, v in data.get("delta", {}).items() if k in ("stop_reason", "stop_sequence")})
            message.setdefault("usage", {}).update(data.get("usage", {}))
    for index, text in partial.items():
        blocks[index]["input"] = json.loads(text) if text else {}
    message["content"] = [blocks[i] for i in sorted(blocks)]
    return message


def parse_json_usage(message: dict[str, Any]) -> Usage:
    u = message.get("usage", {})
    return Usage(input_tokens=u.get("input_tokens", 0), output_tokens=u.get("output_tokens", 0),
                 cache_read=u.get("cache_read_input_tokens", 0) or 0,
                 cache_write=u.get("cache_creation_input_tokens", 0) or 0,
                 stop_reason=message.get("stop_reason"), model=message.get("model"),
                 content_types=[b.get("type", "?") for b in message.get("content", [])])


def estimate_input_tokens(body: dict[str, Any]) -> int:
    return len(json.dumps(body.get("messages", [])) + json.dumps(body.get("system", ""))) // 4


def error_body(kind: str, message: str, code: str | None = None, **detail: Any) -> dict[str, Any]:
    """An Anthropic error body. `code` is the gateway's own typed reason (`yuno_error`), which the worker reads."""
    error: dict[str, Any] = {"type": kind, "message": message}
    if code:
        error.update(yuno_error=code, **detail)
    return {"type": "error", "error": error}
