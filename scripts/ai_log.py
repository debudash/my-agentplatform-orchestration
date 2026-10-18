"""Append an auto entry to docs/AI_LOG.md from a Claude Code hook (D6).

Reads the hook's JSON payload on stdin. Handles two events:
  SubagentStop            -> "auto | subagent | <type> | <description>"
  PostToolUse (Bash)      -> after a `git commit`, "auto | commit | <hash> <subject> (<n> files)"
Never fails the calling hook: any error is swallowed so tooling is not blocked.
"""

import json
import subprocess  # noqa: S404
import sys
from datetime import UTC, datetime
from pathlib import Path

LOG = Path(__file__).resolve().parents[1] / "docs" / "AI_LOG.md"


def _git(*args: str) -> str:
    return subprocess.run(["git", *args], capture_output=True, text=True, cwd=LOG.parents[1],  # noqa: S603, S607
                          timeout=10).stdout.strip()


def _row(kind: str, agent: str, slice_: str, what: str, ref: str) -> str:
    clean = [c.replace("|", "/").replace("\n", " ").strip()[:240] for c in (kind, agent, slice_, what, ref)]
    return f"| {datetime.now(UTC).strftime('%Y-%m-%d %H:%M')} | " + " | ".join(clean) + " |\n"


def _slice_from_branch() -> str:
    branch = _git("rev-parse", "--abbrev-ref", "HEAD")
    for part in branch.replace("/", "-").split("-"):
        if len(part) <= 3 and part[:1] in "sS" and part[1:].isdigit():
            return part.upper()
    return branch or "-"


def main() -> None:
    payload = json.loads(sys.stdin.read() or "{}")
    event = payload.get("hook_event_name", "")
    if event == "SubagentStop":
        agent = payload.get("agent_type") or payload.get("subagent_type") or "subagent"
        what = payload.get("description") or payload.get("agent_description") or "sub-agent finished"
        row = _row("auto", agent, _slice_from_branch(), what, payload.get("agent_id", "-"))
    elif event == "PostToolUse":
        command = (payload.get("tool_input") or {}).get("command", "")
        if "git commit" not in command:
            return
        sha, subject = _git("log", "-1", "--format=%h"), _git("log", "-1", "--format=%s")
        files = len([f for f in _git("show", "--name-only", "--format=", "HEAD").splitlines() if f])
        row = _row("auto", "commit", _slice_from_branch(), f"{subject} ({files} files)", sha)
    else:
        return
    with LOG.open("a", encoding="utf-8") as fh:
        fh.write(row)


if __name__ == "__main__":
    try:
        main()
    except Exception:  # noqa: BLE001 - a logging hook must never break the session
        pass
