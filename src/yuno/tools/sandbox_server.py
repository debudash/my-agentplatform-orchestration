"""sandbox-tools: the only MCP server a sandboxed Agent reaches (S11, decisions A16 and A26).

It runs as its own service on the `sandbox` and `core` networks, with the least-privilege `yuno_sandbox_tools`
database role, and serves two Tools: `stage_artifact` (copy one file out of the throwaway workspace into the
artifact store) and `submit_handoff`. Calls go through the same `_run` as the tools server (Step resolution,
allowlist, limits, Interaction Rules, Decision Trace), and only sandboxed Agents' Steps are served.
"""

from typing import Any

from mcp.server.mcpserver import Context, MCPServer
from starlette.requests import Request
from starlette.responses import JSONResponse

from yuno.domain.models import RuntimeProfile, ToolErrorCode, ToolResult
from yuno.tools import artifacts, handoffs
from yuno.tools.context import StepContext, error
from yuno.tools.server import _run
from yuno.tools.untrusted import UNTRUSTED_NOTE

sandbox_mcp = MCPServer(name="yuno", instructions="Yuno sandbox tools. " + UNTRUSTED_NOTE)
SANDBOXED = RuntimeProfile.sandboxed


@sandbox_mcp.tool(description="Stage one file from your workspace for review and release. Pass the file's name "
                              "(no directories) and its full text content (UTF-8, at most "
                              f"{artifacts.MAX_ARTIFACT_BYTES // 1024} KB). Staging is the only way code leaves "
                              "the sandbox, and a staged file is never executed: a reviewer reads it and a human "
                              "approves its release. Returns artifact_id; list it in your Handoff.")
async def stage_artifact(ctx: Context, name: str, content: str) -> str:
    # The Decision Trace records what was staged, not the code itself: the content lives in the artifact store.
    args = {"name": name, "sha256": artifacts.sha256(content), "bytes": len(content.encode("utf-8"))}

    async def body(step: StepContext) -> ToolResult:
        problem = artifacts.stage_problem(name, content)
        if problem:
            return error(ToolErrorCode.INVALID_ARGS, problem)
        row = await artifacts.stage(step.run_id, step.step_id, name, content)
        return ToolResult(ok=True, data={"artifact_id": str(row.id), "name": row.name, "sha256": row.sha256,
                                         "size": row.size, "status": row.status})

    return await _run(ctx, "stage_artifact", args, body, read_only=False, profile=SANDBOXED)


@sandbox_mcp.tool(description="Finish your Step by submitting your result. `payload` must match the output contract "
                              "in your instructions exactly. If it is rejected, fix the listed problems and call "
                              "this again. After it is accepted, stop.")
async def submit_handoff(ctx: Context, payload: dict[str, Any]) -> str:
    async def body(step: StepContext) -> ToolResult:
        return await handoffs.submit(step, payload)

    return await _run(ctx, "submit_handoff", {"payload": payload}, body, read_only=False, profile=SANDBOXED)


@sandbox_mcp.custom_route("/healthz", methods=["GET"])
async def healthz(_: Request) -> JSONResponse:
    return JSONResponse({"status": "ok"})


def create_app():  # noqa: ANN201
    return sandbox_mcp.streamable_http_app(stateless_http=True, json_response=True, host="0.0.0.0")  # noqa: S104
