"""Cassettes: recorded real model calls, keyed by a normalised hash of the request."""

import copy
import hashlib
import json
import re
from pathlib import Path
from typing import Any

_ENV_BLOCK = re.compile(r"<env>.*?</env>", re.DOTALL)
_UUID = re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b", re.I)
_ISO_TS = re.compile(r"\b\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(:\d{2}(\.\d+)?)?(Z|[+-]\d{2}:?\d{2})?\b")
_SESSION = re.compile(r"\bses_[A-Za-z0-9]+\b")
_MODEL_LINE = re.compile(r"You are powered by the model named [^\n.]+\.?")
_DATE_LINE = re.compile(r"Today's date: [^\n<]*")  # OpenCode's date line, should it appear outside <env>
_TOOL_ID = re.compile(r"\btoolu_[A-Za-z0-9_]+\b")
# ISS-133: since ISS-070, OpenCode runs in slot directories `<root>/slots/<config hash>/<n>-<token[:8]>`, not
# /workspace/steps/<step uuid>, and their paths (e.g. a Skill's <location>) reach the prompt. The UUID scrub
# missed them, so every recording and replay made new slots and new keys (45 misses after the live baseline).
# The whole slot directory is scrubbed: the token is random, and sandboxed slots hash the Step ID.
_SLOT_DIR = re.compile(r"/(?:sandbox-)?workspace/slots/[0-9a-f]+/\d+-[0-9a-f]+")
# ISS-136: a Coder's `ls -l` result lists each file's time ("Oct 19 20:31", or "Mar  2  2025" when older), set
# when the slot was made, so the call after it never replayed. Listing times are scrubbed like ISO timestamps.
_LS_TIME = re.compile(r"\b(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec) [ \d]\d (?:\d{2}:\d{2}| \d{4})\b")
_VOLATILE_KEYS = {"metadata", "cache_control", "stream"}


def _number_tool_ids(text: str) -> str:
    """Tool-use IDs become <tool-1>, <tool-2>... by first appearance, so each tool_result still names its call."""
    seen: dict[str, str] = {}
    return _TOOL_ID.sub(lambda m: seen.setdefault(m.group(0), f"<tool-{len(seen) + 1}>"), text)


def _scrub_text(text: str) -> str:
    text = _ENV_BLOCK.sub("<env/>", text)
    text = _MODEL_LINE.sub("", text)
    text = _DATE_LINE.sub("Today's date: <date>", text)
    text = _SLOT_DIR.sub("<slot>", text)
    text = _UUID.sub("<uuid>", text)
    text = _ISO_TS.sub("<ts>", text)
    text = _LS_TIME.sub("<ts>", text)
    return _SESSION.sub("<session>", text)


def _scrub(obj: Any) -> Any:
    if isinstance(obj, str):
        return _scrub_text(obj)
    if isinstance(obj, list):
        return [_scrub(v) for v in obj]
    if isinstance(obj, dict):
        return {k: _scrub(v) for k, v in obj.items() if k != "cache_control"}
    return obj


def normalise(body: dict[str, Any]) -> dict[str, Any]:
    """Remove run-specific content (IDs, timestamps, dates, OpenCode's env block) so keys are stable.

    Runtime slot directories are scrubbed whole (ISS-133); other Step paths carry UUIDs, which the UUID scrub covers.
    cassette_key also numbers tool-use IDs, which the model mints afresh on every live or scripted call.
    """
    # ISS-002: volatile request keys (stream, metadata) were dropped at every depth, so a tool schema
    # with a property named "stream" or "metadata" hashed the same as one without it. They are
    # request-level options, so they are now dropped only at the top level; cache_control stays
    # ignored everywhere because it is a caching hint, never content.
    top = {k: v for k, v in body.items() if k not in _VOLATILE_KEYS}
    return _scrub(copy.deepcopy(top))


def cassette_key(body: dict[str, Any]) -> str:
    canonical = json.dumps(normalise(body), sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    canonical = _number_tool_ids(canonical)
    return hashlib.sha256(canonical.encode()).hexdigest()


class CassetteStore:
    def __init__(self, root: str | Path):
        self.root = Path(root)

    def _path(self, key: str) -> Path:
        return self.root / key[:2] / f"{key}.json"

    def get(self, key: str) -> dict[str, Any] | None:
        path = self._path(key)
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None

    def put(self, key: str, record: dict[str, Any]) -> None:
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(record, indent=1, ensure_ascii=False), encoding="utf-8")
