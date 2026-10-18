"""The OpenCode adapter: the only module that knows OpenCode exists (ADR 0002).

A Step runs in a runtime slot (`runtime/slots.py`): a workspace directory holding an `opencode.json` that
points the model provider at our gateway, attaches the platform MCP server with the slot's token in a header,
turns off every built-in tool, and defines one agent with the Agent's static prompt, model and tool allowlist.
Skills for the Agent are written to `.opencode/skills/<name>/SKILL.md` in the same directory. Nothing in the
directory is Step-specific, so Steps of the same config reuse the warm OpenCode instance; the Step's own system
text (memory) travels in each prompt's `system` field and its input is the user message.
"""

import asyncio
import contextlib
import hashlib
import json
import shutil
import uuid
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

from yuno.db.events import emit
from yuno.db.session import session_scope
from yuno.domain.models import (
    AgentSpec,
    GatewayErrorCode,
    GatewayLimit,
    RuntimeProfile,
    RuntimeSession,
    SkillCall,
    SkillFile,
    StepOutcome,
    StepSpec,
)
from yuno.observability.logging import get_logger, log_fields
from yuno.observability.tracing import headers_for
from yuno.runtime import slots
from yuno.settings import get_settings

__all__ = ["SESSION_HEADER", "OpenCodeRuntime", "RuntimeSession", "SkillFile", "StepOutcome", "StepSpec", "runtime_for",
           "session_id_from"]  # types: domain

log = get_logger("yuno.runtime")


def session_id_from(headers: Mapping[str, str]) -> str | None:
    """The runtime session a model call came from, so callers need not know the header's name."""
    return headers.get(SESSION_HEADER)


SESSION_HEADER = "x-opencode-session-id"  # the runtime stamps its session id on every model call it makes
AGENT_KEY = "yuno"
PROVIDER = "yuno"
MCP_NAME = "yuno"
PROMPT_TIMEOUT_HEADROOM = 15.0  # seconds past the Step timeout before the prompt HTTP call gives up

# Every built-in OpenCode tool, off by default. Sandboxed Agents get the shell/file ones back.
BUILTIN_TOOLS = ["bash", "edit", "write", "read", "grep", "glob", "list", "patch", "webfetch", "websearch",
                 "codesearch", "todowrite", "todoread", "task", "skill", "question", "lsp", "multiedit"]
SANDBOX_TOOLS = ["bash", "edit", "write", "read", "grep", "glob", "list"]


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


def _base_config(model: str, headers: dict[str, str] | None = None, sandboxed: bool = False) -> dict[str, Any]:
    """What every workspace config shares: OpenCode extras off, and the gateway as the only model provider."""
    s = get_settings()
    gateway = s.sandbox_gateway_url if sandboxed else s.gateway_url  # ISS-123: the sandbox has its own gateway
    options: dict[str, Any] = {"baseURL": f"{gateway}/v1", "apiKey": "yuno-internal"}
    if headers:
        options["headers"] = headers
    return {
        "$schema": "https://opencode.ai/config.json",
        "share": "disabled", "autoupdate": False, "snapshot": False, "lsp": False, "formatter": False,
        "provider": {PROVIDER: {
            "npm": "@ai-sdk/anthropic", "name": "Yuno gateway", "options": options,
            "models": {model: {"id": model, "name": model, "tool_call": True,
                               "limit": {"context": 200000, "output": 16000}}},
        }},
        "default_agent": AGENT_KEY,
    }


def build_config(spec: StepSpec, slot_token: str = "") -> dict[str, Any]:
    s = get_settings()
    model = spec.agent.model
    tools = tool_map(spec.agent)
    skill_rules = {"*": "deny", **{name: "allow" for name in spec.agent.skills}}
    # S11 (A26): the sandbox reaches no tools server but its own, sandbox-tools; the gateway is on its network too.
    tools_url = s.sandbox_tools_url if spec.agent.runtime_profile == RuntimeProfile.sandboxed else s.tools_url
    return {
        **_base_config(model, sandboxed=spec.agent.runtime_profile == RuntimeProfile.sandboxed),
        "mcp": {MCP_NAME: {"type": "remote", "url": f"{tools_url}/mcp", "enabled": True, "oauth": False,
                           "headers": {"X-Yuno-Step": slot_token},
                           # a held tool call (A24) may wait most of the Step; the Step timeout still bounds it
                           "timeout": int((spec.timeout_seconds + PROMPT_TIMEOUT_HEADROOM) * 1000)}},
        "tools": tools,
        "permission": {"edit": "allow" if spec.agent.runtime_profile == RuntimeProfile.sandboxed else "deny",
                       "bash": "allow" if spec.agent.runtime_profile == RuntimeProfile.sandboxed else "deny",
                       "webfetch": "deny", "skill": skill_rules, "external_directory": "deny"},
        "agent": {AGENT_KEY: {"mode": "primary", "model": f"{PROVIDER}/{model}", "prompt": spec.system_prompt,
                              "tools": tools, "permission": {"skill": skill_rules}, "steps": 60}},
    }


def config_hash(spec: StepSpec, base_url: str) -> str:
    """Identifies everything static about a Step's runtime: the slot pool key."""
    static = {"config": build_config(spec), "skills": [f.model_dump() for f in spec.skills], "runtime": base_url}
    return hashlib.sha256(json.dumps(static, sort_keys=True).encode()).hexdigest()


def slot_key(spec: StepSpec, base_url: str) -> tuple[str, bool]:
    """The slot pool a Step leases from, and whether its slot may be reused by later Steps."""
    # ISS-084: sandboxed Agents shared pooled directories, so files one Run wrote in the sandbox were there for the
    # next Run of the same config (A16 requires a throwaway workspace). A sandboxed Step gets a key of its own, and
    # its slot is retired (directory removed) after the Step; only standard Agents, which can't write files, pool.
    if spec.agent.runtime_profile == RuntimeProfile.sandboxed:
        return hashlib.sha256(f"sandbox:{spec.step_id}".encode()).hexdigest(), False
    return config_hash(spec, base_url), True


def write_workspace(spec: StepSpec, directory: Path, slot_token: str) -> Path:
    """Write the slot's config and Skills, and remove Skills it no longer has. Identical files are left untouched."""
    directory.mkdir(parents=True, exist_ok=True)
    skills_dir = directory / ".opencode" / "skills"
    if skills_dir.is_dir():  # ISS-084: a stale SKILL.md in a pooled directory would stay loadable
        for stale in skills_dir.iterdir():
            if stale.name not in {skill.name for skill in spec.skills}:
                shutil.rmtree(stale, ignore_errors=True)
    files = {directory / "opencode.json": json.dumps(build_config(spec, slot_token), indent=1)}
    for skill in spec.skills:
        # ISS-060: the description was written as a bare YAML scalar, so ": " or " #" in it broke or cut the
        # frontmatter and OpenCode could not list the Skill. A JSON string is a valid double-quoted YAML scalar,
        # so any text round-trips. Names are already restricted to [a-z0-9-] by SkillSpec.
        files[directory / ".opencode" / "skills" / skill.name / "SKILL.md"] = (
            f"---\nname: {skill.name}\ndescription: {json.dumps(skill.description)}\n---\n\n{skill.body}\n")
    for path, content in files.items():
        if not path.exists() or path.read_text(encoding="utf-8") != content:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")
    return directory


def gateway_error(err: dict[str, Any]) -> dict[str, Any]:
    """The gateway's typed error fields from an OpenCode APIError (`data.responseBody` holds our error body)."""
    raw = (err.get("data") or {}).get("responseBody")
    try:
        error = json.loads(raw).get("error") if isinstance(raw, str) else None
    except ValueError:
        return {}
    if not isinstance(error, dict) or error.get("yuno_error") not in set(GatewayErrorCode):
        return {}
    limit = error.get("yuno_limit")
    return {"yuno_error": error["yuno_error"], "yuno_limit": limit if limit in set(GatewayLimit) else None}


_warm: set[str] = set()  # OpenCode servers this process has warmed up
_warm_lock = asyncio.Lock()
_disposals: set[asyncio.Task] = set()  # retired slots being disposed in the background


def warmup_config(sandboxed: bool = False) -> dict[str, Any]:
    """A config whose model calls the gateway answers itself (x-yuno-purpose: warmup), with no tools."""
    model = get_settings().default_agent_model
    return {
        **_base_config(model, {"x-yuno-purpose": "warmup"}, sandboxed=sandboxed),
        "tools": {name: False for name in BUILTIN_TOOLS},
        "agent": {AGENT_KEY: {"mode": "primary", "model": f"{PROVIDER}/{model}", "prompt": "Reply ok.",
                              "tools": {name: False for name in BUILTIN_TOOLS}, "steps": 1}},
    }


class OpenCodeRuntime:
    """Drives one OpenCode server (standard or sandboxed) over its HTTP API."""

    def __init__(self, base_url: str, root: Path = slots.SLOT_ROOT):
        self.base_url = base_url.rstrip("/")
        self.root = root  # where this runtime's slot workspaces live: a volume it shares with the worker

    async def ensure_warm(self) -> None:
        """Run one complete prompt on this OpenCode server before any Step can be aborted on it."""
        # ISS-080: aborting a session while a freshly started OpenCode process loaded its model provider for the
        # first time left that process broken: every later prompt, in any directory, answered 500 ("All fibers
        # interrupted without error" in getModel) until a restart. One uninterrupted warm-up prompt per server
        # (answered by the gateway, no model call) loads the provider first, so later aborts are harmless.
        if self.base_url in _warm:
            return
        async with _warm_lock:
            if self.base_url in _warm:
                return
            warmup_dir = self.root / "warmup"
            warmup_dir.mkdir(parents=True, exist_ok=True)
            (warmup_dir / "opencode.json").write_text(json.dumps(warmup_config(sandboxed=self.root == slots.SANDBOX_SLOT_ROOT), indent=1), encoding="utf-8")
            params = {"directory": str(warmup_dir)}
            async with self._client(120.0) as c:
                r = await c.post("/session", params=params, json={"title": "warm-up"})
                r.raise_for_status()
                r = await c.post(f"/session/{r.json()['id']}/message", params=params, json={
                    "parts": [{"type": "text", "text": "warm up"}], "agent": AGENT_KEY,
                    "model": {"providerID": PROVIDER, "modelID": get_settings().default_agent_model}})
                r.raise_for_status()
                ok = not (r.json().get("info") or {}).get("error")
            async with session_scope() as s:
                await emit(s, None, "runtime_warmup", {"runtime": self.base_url, "ok": ok})
            await self.dispose(warmup_dir)  # the provider stays loaded in the process; the instance isn't needed
            if ok:
                _warm.add(self.base_url)

    def mark_cold(self) -> None:
        """After a runtime failure (the server may have restarted), warm up again before the next Step."""
        _warm.discard(self.base_url)

    def _client(self, timeout: float = 30.0) -> httpx.AsyncClient:
        # The Step's trace context (S12); OpenCode ignores it, but its own logs and proxies can see it.
        return httpx.AsyncClient(base_url=self.base_url, timeout=httpx.Timeout(timeout, connect=10.0),
                                 headers=headers_for(self.base_url))

    async def healthy(self) -> bool:
        async with self._client(5.0) as c:
            r = await c.get("/global/health")
            return r.status_code == 200 and r.json().get("healthy", False)

    async def create_session(self, spec: StepSpec) -> RuntimeSession:
        # ISS-070: each Step wrote a new directory (the MCP header and prompt held Step data), so OpenCode booted a
        # new instance per Step: config load, MCP connect and tool setup, ~14 s before the first model call. Steps
        # now lease a slot keyed by the static config; the header carries the slot token, which tools/context maps
        # to the leased Step, so the directory never changes and the instance stays warm between Steps.
        await self.ensure_warm()
        settings = get_settings()
        step_id = uuid.UUID(spec.step_id)
        key, pooled = slot_key(spec, self.base_url)
        slot = await slots.lease(key, self.base_url, step_id, settings.lease_seconds, settings.worker_concurrency,
                                 self.root, exclusive=spec.agent.runtime_profile == RuntimeProfile.sandboxed)
        try:
            directory = write_workspace(spec, Path(slot.directory), slot.token)
            async with self._client() as c:
                r = await c.post("/session", params={"directory": str(directory)},
                                 json={"title": f"step {spec.step_id}"})
                r.raise_for_status()
                session = RuntimeSession(session_id=r.json()["id"], directory=str(directory), slot_token=slot.token,
                                         pooled=pooled)
            await slots.set_session(slot.token, step_id, session.session_id)
            return session
        except BaseException:  # a session may exist even though we never saw it (ISS-082): retire, never reuse
            if await slots.retire(slot.token) is not None:
                await self.dispose(Path(slot.directory))
            raise

    async def prompt(self, session: RuntimeSession, spec: StepSpec, text: str) -> StepOutcome:
        body: dict[str, Any] = {"parts": [{"type": "text", "text": text}], "agent": AGENT_KEY,
                                "model": {"providerID": PROVIDER, "modelID": spec.agent.model}}
        if spec.step_system:
            body["system"] = spec.step_system  # appended to the agent's static prompt for this message
        # ISS-068: the HTTP read timeout equalled the Step timeout and the supervisor's deadline starts earlier
        # (after session creation) but is checked every 2 s, so either could fire first: a timed-out Step ended as
        # "runtime unavailable: ReadTimeout". The worker owns the deadline; the call gets headroom past it.
        async with self._client(spec.timeout_seconds + PROMPT_TIMEOUT_HEADROOM) as c:
            r = await c.post(f"/session/{session.session_id}/message", params={"directory": session.directory},
                             json=body)
            r.raise_for_status()
            data = r.json()
        info = data.get("info", {})
        err = info.get("error")
        message = None
        kind = None
        gateway: dict[str, Any] = {}
        if err:
            kind = err.get("name") or err.get("type") or "error"
            message = json.dumps(err.get("data", err))[:2000]
            gateway = gateway_error(err)
        return StepOutcome(
            session_id=session.session_id, error=message, error_kind=kind, finish=info.get("finish"),
            gateway_error=gateway.get("yuno_error"), gateway_limit=gateway.get("yuno_limit"),
            skills=await self.skill_calls(session))

    async def skill_calls(self, session: RuntimeSession) -> list[SkillCall]:
        """The prompt reply holds only the last assistant message; earlier tool calls are in the session history."""
        async with self._client(10.0) as c:
            r = await c.get(f"/session/{session.session_id}/message", params={"directory": session.directory})
            r.raise_for_status()
        return skills_loaded([p for m in r.json() if (m.get("info") or {}).get("role") == "assistant"
                              for p in m.get("parts", [])])

    async def renew(self, session: RuntimeSession, step_id: uuid.UUID) -> None:
        await slots.renew(session.slot_token, step_id, get_settings().lease_seconds)

    async def abort(self, session: RuntimeSession) -> None:
        async with self._client(10.0) as c:
            await c.post(f"/session/{session.session_id}/abort", params={"directory": session.directory})

    async def release(self, session: RuntimeSession, step_id: uuid.UUID, reusable: bool = True) -> None:
        """Give the slot back for the next Step. A stopped session may still be winding down, so its slot is
        retired (instance disposed) instead, and no late tool call can reach another Step."""
        if reusable and session.pooled:
            await slots.release(session.slot_token, step_id)
            return
        slot = await slots.retire(session.slot_token)  # the token is dead from here on
        if slot is not None:  # disposing can take seconds; it must not hold up the Step's end
            task = asyncio.create_task(self.dispose(Path(slot.directory)))
            _disposals.add(task)
            task.add_done_callback(_disposals.discard)

    async def dispose(self, directory: Path) -> None:
        async with self._client(10.0) as c:
            try:
                await c.post("/instance/dispose", params={"directory": str(directory)})
            except httpx.HTTPError:
                pass
        shutil.rmtree(directory, ignore_errors=True)
        # ISS-120: every sandboxed Step has a config key of its own (ISS-084), so removing only the slot directory
        # left an empty slots/<config hash> directory per Step on the sandbox volume. The config directory goes
        # too once its last slot does; rmdir refuses a non-empty one, and a slot leased meanwhile recreates it.
        if directory.parent not in (self.root, slots.SLOT_ROOT, slots.SANDBOX_SLOT_ROOT):
            with contextlib.suppress(OSError):
                directory.parent.rmdir()


def runtime_for(agent: AgentSpec) -> OpenCodeRuntime:
    s = get_settings()
    if agent.runtime_profile == RuntimeProfile.sandboxed:
        return OpenCodeRuntime(s.opencode_sandbox_url, slots.SANDBOX_SLOT_ROOT)
    return OpenCodeRuntime(s.opencode_url)


async def abort_step(step_id: uuid.UUID, session_id: str | None) -> None:
    """Stop a Step's session from outside its worker (the watchdog) and retire the slot it ran in."""
    slot = await slots.for_step(step_id)
    if slot is None:
        return
    runtime = OpenCodeRuntime(slot.base_url)
    session_id = session_id or slot.session_id
    session = RuntimeSession(session_id=session_id or "", directory=slot.directory, slot_token=slot.token)
    if session_id:
        try:
            await runtime.abort(session)
        except httpx.HTTPError:
            log.warning("abort failed", extra=log_fields(step_id=str(step_id)))
    await runtime.release(session, step_id, reusable=False)


async def reap_stale_slots() -> None:
    """Watchdog: abort the sessions of slots whose lease lapsed (their worker died) and dispose their instances."""
    for slot in await slots.take_stale():
        runtime = OpenCodeRuntime(slot.base_url)
        if slot.session_id:
            try:
                await runtime.abort(RuntimeSession(session_id=slot.session_id, directory=slot.directory,
                                                   slot_token=slot.token))
            except httpx.HTTPError:
                log.warning("abort of a stale slot's session failed", extra=log_fields(slot=slot.slot))
        await runtime.dispose(Path(slot.directory))
        log.info("stale runtime slot retired", extra=log_fields(config=slot.config_hash[:12], slot=slot.slot))


async def dispose_idle() -> None:
    """Worker tick: dispose the instances of slots nobody has used for a while (including replaced configs)."""
    settings = get_settings()
    for slot in await slots.take_idle(settings.runtime_slot_idle_seconds, settings.runtime_slots_kept_idle):
        await OpenCodeRuntime(slot.base_url).dispose(Path(slot.directory))
        log.info("runtime slot disposed", extra=log_fields(config=slot.config_hash[:12], slot=slot.slot))
