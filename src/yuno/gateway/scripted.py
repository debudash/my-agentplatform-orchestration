"""Scripted model: tests define what the 'model' does, turn by turn, including misbehaviour.

A script is a list of turns. The turn used is the number of assistant messages already in the request,
so the behaviour is stateless and deterministic. Turn shapes:
  {"tool": "<name or suffix>", "input": {...}}   call a tool
  {"tools": [{"tool": ..., "input": ...}, ...]}   several tool calls in one turn
  {"text": "..."}                                 final text, end_turn
  {"status": 529, "times": 2}                     return an HTTP error (for retry tests)
  {"stop_reason": "refusal"}                      a refusal
  {"repeat_last": true}                           repeat the previous turn forever (loop tests)
"""

import json
import uuid
from typing import Any

from yuno.gateway.anthropic_wire import message_json


def resolve_tool_name(wanted: str, tools: list[dict[str, Any]]) -> str:
    names = [t.get("name", "") for t in tools]
    if wanted in names:
        return wanted
    for name in names:
        if name.endswith("_" + wanted) or name.endswith(wanted):
            return name
    return wanted


def assistant_turns(body: dict[str, Any]) -> int:
    return sum(1 for m in body.get("messages", []) if m.get("role") == "assistant")


def pick_turn(turns: list[dict[str, Any]], index: int) -> dict[str, Any]:
    if not turns:
        return {"text": "No script defined."}
    if index < len(turns):
        turn = turns[index]
        if turn.get("repeat_last") and index > 0:
            return pick_turn(turns, index - 1)
        return turn
    last = turns[-1]
    if last.get("repeat_last") and len(turns) > 1:
        return turns[-2]
    return {"text": "Done."}


def _text_of(content: Any) -> str:
    if isinstance(content, str):
        return content
    return "\n".join(b.get("text", "") for b in content or [] if isinstance(b, dict) and b.get("type") == "text")


def capture_enabled(mode: str, eval_mode: bool, test_capture_prompts: bool) -> bool:
    """Prompts are recorded only by the scripted model, and only when a test or eval run asks for it."""
    return mode == "scripted" and (eval_mode or test_capture_prompts)


def prompt_capture(body: dict[str, Any]) -> dict[str, str]:
    """What the platform sent at the start of a Step (system prompt + first user message), for tests only.

    Scripted mode exists only in tests, so recording it never stores live model traffic. emit() redacts it.
    """
    first_user = next((m for m in body.get("messages", []) if m.get("role") == "user"), {})
    return {"system": _text_of(body.get("system")), "user": _text_of(first_user.get("content"))}


def render_turn(turn: dict[str, Any], body: dict[str, Any], model: str) -> dict[str, Any]:
    tools = body.get("tools", [])
    calls = turn.get("tools") or ([turn] if "tool" in turn else [])
    est_in = len(json.dumps(body.get("messages", []))) // 4 + 50
    if calls:
        content = [{"type": "tool_use", "id": f"toolu_{uuid.uuid4().hex[:20]}",
                    "name": resolve_tool_name(c["tool"], tools), "input": c.get("input", {})} for c in calls]
        return message_json(model, content, "tool_use", est_in, 40 * len(calls))
    if turn.get("stop_reason") == "refusal":
        return message_json(model, [], "refusal", est_in, 1)
    return message_json(model, [{"type": "text", "text": turn.get("text", "Done.")}], "end_turn", est_in, 20)
