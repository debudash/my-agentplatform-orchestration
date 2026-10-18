"""Scripted model: tests define what the 'model' does, turn by turn, including misbehaviour.

A script is a list of turns. The turn used is the number of assistant messages already in the request (error
turns produce no message, so they are not counted), so the behaviour is stateless and deterministic. Turn shapes:
  {"tool": "<name or suffix>", "input": {...}}   call a tool
  {"tools": [{"tool": ..., "input": ...}, ...]}   several tool calls in one turn
  {"text": "..."}                                 final text, end_turn
  {"text": "...", "tools": [...]}                 narration text, then the tool calls (one assistant message)
  {"status": 529, "times": 2, "retry_after": 0.2} an upstream HTTP error before the next turn, `times` times (the
                                                  gateway retries up to 3 times; more reach the client)
  {"sleep": 2, ...}                               wait before answering (timeouts, cancellation), then the turn
  {"stop_reason": "refusal", "fallback": {...}}   a refusal; the fallback model answers with `fallback`
  {"repeat_last": true}                           repeat the previous turn forever (loop tests)
  {"replay": true}                                answer this request as replay mode would (Cassette-miss tests)

Evidence placeholders: evidence IDs are content hashes, unknown until the tools run, so string values in a
turn's `input` may refer to them. Each tool_result block already in the request is parsed (JSON text, possibly
nested in JSON strings or text blocks) for the ToolResult's own `evidence_id`; `untrusted_text` is never read.
Results without one (errors, submit_handoff) are skipped, so the list is in tool-result order:
  "$evidence[0]"     the first tool result's ID; "$evidence[-1]" the most recent one's
                     (also substituted inside longer strings; left as-is if out of range)
  "$evidence_all"    every distinct ID, when it is the entire value; comma-joined inside a string
Result placeholders (S11), for IDs a tool returns that the script can't know, and output of built-in tools:
  "$data[-1].artifact_id"  the field from the most recent tool result whose `data` has that field (the value
                           keeps its type when it is the entire string)
  "$tool_text[-1]"         the full text of the most recent tool_result block (e.g. what `bash` printed)
"""

import json
import re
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


_PLACEHOLDER = re.compile(r"\$evidence\[(-?\d+)\]")
_DATA = re.compile(r"\$data\[(-?\d+)\]\.([A-Za-z_][A-Za-z0-9_]*)")
_TEXT = re.compile(r"\$tool_text\[(-?\d+)\]")
_MAX_DEPTH = 6


def _result_evidence(value: Any, depth: int = 0) -> str | None:
    """The evidence_id of one tool result, found by parsing its JSON layers, never inside untrusted_text."""
    if depth > _MAX_DEPTH:
        return None
    if isinstance(value, str):
        try:
            return _result_evidence(json.loads(value), depth + 1)
        except ValueError:
            return None
    if isinstance(value, list):
        return next((e for v in value if (e := _result_evidence(v, depth + 1))), None)
    if isinstance(value, dict):
        if isinstance(value.get("evidence_id"), str):
            return value["evidence_id"]
        inner = [v for k, v in value.items() if k not in ("untrusted_text", "evidence_id")]
        return next((e for v in inner if (e := _result_evidence(v, depth + 1))), None)
    return None


def evidence_ids(body: dict[str, Any]) -> list[str]:
    """One evidence ID per tool_result block that has one, oldest first."""
    found: list[str] = []
    for m in body.get("messages", []):
        content = m.get("content")
        if not isinstance(content, list):
            continue
        for block in content:
            if isinstance(block, dict) and block.get("type") == "tool_result":
                eid = _result_evidence(block.get("content"))
                if eid:
                    found.append(eid)
    return found


def _tool_results(body: dict[str, Any]) -> list[Any]:
    return [block.get("content") for m in body.get("messages", []) if isinstance(m.get("content"), list)
            for block in m["content"] if isinstance(block, dict) and block.get("type") == "tool_result"]


def _result_data(value: Any, depth: int = 0) -> dict[str, Any] | None:
    """The `data` object of one ToolResult, found by parsing its JSON layers like `_result_evidence`."""
    if depth > _MAX_DEPTH:
        return None
    if isinstance(value, str):
        try:
            return _result_data(json.loads(value), depth + 1)
        except ValueError:
            return None
    if isinstance(value, list):
        return next((d for v in value if (d := _result_data(v, depth + 1)) is not None), None)
    if isinstance(value, dict):
        if "ok" in value and isinstance(value.get("data"), dict):
            return value["data"]
        inner = [v for k, v in value.items() if k != "untrusted_text"]
        return next((d for v in inner if (d := _result_data(v, depth + 1)) is not None), None)
    return None


def _result_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    return "".join(b.get("text", "") for b in content or [] if isinstance(b, dict) and b.get("type") == "text")


def resolve_placeholders(turn: dict[str, Any], body: dict[str, Any]) -> dict[str, Any]:
    ids = evidence_ids(body)
    distinct = list(dict.fromkeys(ids))
    results = _tool_results(body)
    datas = [d for r in results if (d := _result_data(r)) is not None]
    texts = [_result_text(r) for r in results]

    def one(match: re.Match) -> str:
        i = int(match.group(1))
        return ids[i] if -len(ids) <= i < len(ids) else match.group(0)

    def field(match: re.Match) -> Any:  # S11: the i-th earlier result whose data has this field
        i, name = int(match.group(1)), match.group(2)
        having = [d[name] for d in datas if name in d]
        return having[i] if -len(having) <= i < len(having) else match.group(0)

    def text(match: re.Match) -> str:  # S11: what a built-in tool (e.g. bash) printed, to stage it as an artifact
        i = int(match.group(1))
        return texts[i] if -len(texts) <= i < len(texts) else match.group(0)

    def walk(value: Any) -> Any:
        if isinstance(value, str):
            if value == "$evidence_all":
                return distinct
            if whole := _DATA.fullmatch(value):
                return field(whole)
            value = _DATA.sub(lambda m: str(field(m)), value)
            value = _TEXT.sub(text, value)
            return _PLACEHOLDER.sub(one, value.replace("$evidence_all", ", ".join(distinct)))
        if isinstance(value, list):
            return [walk(v) for v in value]
        if isinstance(value, dict):
            return {k: walk(v) for k, v in value.items()}
        return value

    return walk(turn)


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


def capture_enabled(mode: str, test_capture_prompts: bool) -> bool:
    """Prompts are recorded only by the scripted model, and only when the test stack asks for it."""
    return mode == "scripted" and test_capture_prompts


def prompt_capture(body: dict[str, Any]) -> dict[str, str]:
    """What the platform sent at the start of a Step (system prompt + first user message), for tests only.

    Scripted mode exists only in tests, so recording it never stores live model traffic. emit() redacts it.
    """
    first_user = next((m for m in body.get("messages", []) if m.get("role") == "user"), {})
    return {"system": _text_of(body.get("system")), "user": _text_of(first_user.get("content"))}
def is_error_turn(turn: dict[str, Any]) -> bool:
    return "status" in turn


def plan_turn(turns: list[dict[str, Any]], index: int) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """The error turns to answer first, then the content turn for the request with `index` assistant messages.

    An error turn produces no assistant message, so it takes no place in the index: the errors served before the
    n-th content turn are the ones written between it and the previous content turn.
    """
    content = [i for i, t in enumerate(turns) if not is_error_turn(t)]
    turn = pick_turn([turns[i] for i in content], index)
    if index > len(content):
        return [], turn
    start = content[index - 1] + 1 if index > 0 else 0
    end = content[index] if index < len(content) else len(turns)
    return [t for t in turns[start:end] if is_error_turn(t)], turn


def render_turn(turn: dict[str, Any], body: dict[str, Any], model: str) -> dict[str, Any]:
    tools = body.get("tools", [])
    calls = turn.get("tools") or ([turn] if "tool" in turn else [])
    est_in = len(json.dumps(body.get("messages", []))) // 4 + 50
    if calls:
        narration = [{"type": "text", "text": turn["text"]}] if turn.get("text") else []
        content = narration + [{"type": "tool_use", "id": f"toolu_{uuid.uuid4().hex[:20]}",
                                "name": resolve_tool_name(c["tool"], tools), "input": c.get("input", {})}
                               for c in calls]
        return message_json(model, content, "tool_use", est_in, 40 * len(calls) + (10 if narration else 0))
    if turn.get("stop_reason") == "refusal":
        return message_json(model, [], "refusal", est_in, 1)
    return message_json(model, [{"type": "text", "text": turn.get("text", "Done.")}], "end_turn", est_in, 20)
