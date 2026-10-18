"""The OpenCode adapter: the only module that knows OpenCode exists (ADR 0002).

Each Step gets its own workspace directory holding an `opencode.json` that points the model provider at
our gateway, attaches the platform MCP server with this Step's ID in a header, turns off every built-in
tool, and defines one agent with the Agent's prompt, model and tool allowlist. Skills for the Agent are
written to `.opencode/skills/<name>/SKILL.md` in the same directory.
"""

import json
import shutil
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

from yuno.domain.models import AgentSpec, RuntimeProfile, SkillCall
from yuno.settings import get_settings

WORKSPACE_ROOT = Path("/workspace/steps")
AGENT_KEY = "yuno"
PROVIDER = "yuno"
MCP_NAME = "yuno"
PROMPT_TIMEOUT_HEADROOM = 15.0  # seconds past the Step timeout before the prompt HTTP call gives up

# Every built-in OpenCode tool, off by default. Sandboxed Agents get the shell/file ones back.
BUILTIN_TOOLS = ["bash", "edit", "write", "read", "grep", "glob", "list", "patch", "webfetch", "websearch",
                 "codesearch", "todowrite", "todoread", "task", "skill", "question", "lsp", "multiedit"]
SANDBOX_TOOLS = ["bash", "edit", "write", "read", "grep", "glob", "list"]


@dataclass
class SkillFile:
    name: str
    description: str
    body: str
    version: int = 0


@dataclass
class StepSpec:
    step_id: str
    agent: AgentSpec
    system_prompt: str
    user_message: str
    timeout_seconds: float
    skills: list[SkillFile] = field(default_factory=list)


@dataclass
class StepOutcome:
    session_id: str
    error: str | None = None
    error_kind: str | None = None
    finish: str | None = None
    skills: list[SkillCall] = field(default_factory=list)  # built-in `skill` tool calls in the session


def skills_loaded(parts: list[dict[str, Any]]) -> list[SkillCall]:
    """OpenCode's built-in `skill` tool calls: which Skill (from the call input) and whether it loaded."""
    calls = []
    for p in parts:
        if p.get("type") == "tool" and p.get("tool") == "skill":
            state = p.get("state") or {}
            started = (state.get("time") or {}).get("start")  # epoch milliseconds
            calls.append(SkillCall(call_id=p.get("callID") or p.get("id") or "", status=state.get("status"),
                                   skill=(state.get("input") or {}).get("name"),
                                   started_at=datetime.fromtimestamp(started / 1000, UTC) if started else None))
    return calls


def mcp_tool_name(tool: str) -> str:
    return f"{MCP_NAME}_{tool}"


def tool_map(agent: AgentSpec) -> dict[str, bool]:
    tools = {name: False for name in BUILTIN_TOOLS}
    if agent.runtime_profile == RuntimeProfile.sandboxed:
        tools.update({name: True for name in SANDBOX_TOOLS})
    # ISS-062: `tools.skill: true` became an allow-everything skill permission that overrode the per-Skill rules,
    # so any SKILL.md on disk loaded. With Skills attached the key is left out and `permission.skill` decides;
    # without any, the tool stays hidden.
    if agent.skills:
        del tools["skill"]
    tools[f"{MCP_NAME}_*"] = False
    for t in [*agent.tools, "submit_handoff"]:
        if t not in agent.denied_tools:
            tools[mcp_tool_name(t)] = True
    return tools


def build_config(spec: StepSpec) -> dict[str, Any]:
    s = get_settings()
    model = spec.agent.model
    tools = tool_map(spec.agent)
    skill_rules = {"*": "deny", **{name: "allow" for name in spec.agent.skills}}
    return {
        "$schema": "https://opencode.ai/config.json",
        "share": "disabled", "autoupdate": False, "snapshot": False, "lsp": False, "formatter": False,
        "provider": {PROVIDER: {
            "npm": "@ai-sdk/anthropic", "name": "Yuno gateway",
            "options": {"baseURL": f"{s.gateway_url}/v1", "apiKey": "yuno-internal"},
            "models": {model: {"id": model, "name": model, "tool_call": True,
                               "limit": {"context": 200000, "output": 16000}}},
        }},
        "mcp": {MCP_NAME: {"type": "remote", "url": f"{s.tools_url}/mcp", "enabled": True, "oauth": False,
                           "headers": {"X-Yuno-Step": spec.step_id},
                           # a held tool call (A24) may wait most of the Step; the Step timeout still bounds it
                           "timeout": int((spec.timeout_seconds + PROMPT_TIMEOUT_HEADROOM) * 1000)}},
        "tools": tools,
        "permission": {"edit": "allow" if spec.agent.runtime_profile == RuntimeProfile.sandboxed else "deny",
                       "bash": "allow" if spec.agent.runtime_profile == RuntimeProfile.sandboxed else "deny",
                       "webfetch": "deny", "skill": skill_rules, "external_directory": "deny"},
        "agent": {AGENT_KEY: {"mode": "primary", "model": f"{PROVIDER}/{model}", "prompt": spec.system_prompt,
                              "tools": tools, "permission": {"skill": skill_rules}, "steps": 60}},
        "default_agent": AGENT_KEY,
    }


def write_workspace(spec: StepSpec) -> Path:
    directory = WORKSPACE_ROOT / spec.step_id
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "opencode.json").write_text(json.dumps(build_config(spec), indent=1), encoding="utf-8")
    for skill in spec.skills:
        skill_dir = directory / ".opencode" / "skills" / skill.name
        skill_dir.mkdir(parents=True, exist_ok=True)
        # ISS-060: the description was written as a bare YAML scalar, so ": " or " #" in it broke or cut the
        # frontmatter and OpenCode could not list the Skill. A JSON string is a valid double-quoted YAML scalar,
        # so any text round-trips. Names are already restricted to [a-z0-9-] by SkillSpec.
        (skill_dir / "SKILL.md").write_text(
            f"---\nname: {skill.name}\ndescription: {json.dumps(skill.description)}\n---\n\n{skill.body}\n",
            encoding="utf-8")
    return directory


class OpenCodeRuntime:
    """Drives one OpenCode server (standard or sandboxed) over its HTTP API."""

    def __init__(self, base_url: str):
        self.base_url = base_url.rstrip("/")

    def _client(self, timeout: float = 30.0) -> httpx.AsyncClient:
        return httpx.AsyncClient(base_url=self.base_url, timeout=httpx.Timeout(timeout, connect=10.0))

    async def healthy(self) -> bool:
        async with self._client(5.0) as c:
            r = await c.get("/global/health")
            return r.status_code == 200 and r.json().get("healthy", False)

    async def create_session(self, spec: StepSpec) -> tuple[str, Path]:
        directory = write_workspace(spec)
        async with self._client() as c:
            r = await c.post("/session", params={"directory": str(directory)},
                             json={"title": f"step {spec.step_id}"})
            r.raise_for_status()
            return r.json()["id"], directory

    async def prompt(self, session_id: str, directory: Path, spec: StepSpec, text: str) -> StepOutcome:
        body = {"parts": [{"type": "text", "text": text}], "agent": AGENT_KEY,
                "model": {"providerID": PROVIDER, "modelID": spec.agent.model}}
        # ISS-068: the HTTP read timeout equalled the Step timeout and the supervisor's deadline starts earlier
        # (after session creation) but is checked every 2 s, so either could fire first: a timed-out Step ended as
        # "runtime unavailable: ReadTimeout". The worker owns the deadline; the call gets headroom past it.
        async with self._client(spec.timeout_seconds + PROMPT_TIMEOUT_HEADROOM) as c:
            r = await c.post(f"/session/{session_id}/message", params={"directory": str(directory)}, json=body)
            r.raise_for_status()
            data = r.json()
        info = data.get("info", {})
        err = info.get("error")
        message = None
        kind = None
        if err:
            kind = err.get("name") or err.get("type") or "error"
            message = json.dumps(err.get("data", err))[:2000]
        return StepOutcome(session_id=session_id, error=message, error_kind=kind, finish=info.get("finish"),
                           skills=await self.skill_calls(session_id, directory))

    async def skill_calls(self, session_id: str, directory: Path) -> list[SkillCall]:
        """The prompt reply holds only the last assistant message; earlier tool calls are in the session history."""
        async with self._client(10.0) as c:
            r = await c.get(f"/session/{session_id}/message", params={"directory": str(directory)})
            r.raise_for_status()
        return skills_loaded([p for m in r.json() if (m.get("info") or {}).get("role") == "assistant"
                              for p in m.get("parts", [])])

    async def abort(self, session_id: str, directory: Path) -> None:
        async with self._client(10.0) as c:
            await c.post(f"/session/{session_id}/abort", params={"directory": str(directory)})

    async def dispose(self, directory: Path) -> None:
        async with self._client(10.0) as c:
            try:
                await c.post("/instance/dispose", params={"directory": str(directory)})
            except httpx.HTTPError:
                pass
        shutil.rmtree(directory, ignore_errors=True)


def runtime_for(agent: AgentSpec) -> OpenCodeRuntime:
    s = get_settings()
    url = s.opencode_sandbox_url if agent.runtime_profile == RuntimeProfile.sandboxed else s.opencode_url
    return OpenCodeRuntime(url)
