"""S11: Workflow Templates, the network-isolated sandbox and approval-gated release of sandboxed artifacts.

Runs use the scripted model against the real `opencode-sandbox` container: the Coder's `bash` calls are OpenCode's
own built-in tool, executed inside the sandbox.
"""

import hashlib
import re
import uuid
from pathlib import Path
from typing import Any

import httpx
from sqlalchemy import select

from tests.conftest import set_script, unique, wait_for_run
from tests.integration.approvals import actions, decide, wait_action
from yuno.db.models import Artifact
from yuno.db.session import session_scope

RELEASED = Path("data/released")  # the worker's release directory, mounted into the test container too
REPO = Path(__file__).resolve().parents[2]
ADD_JS = "export function add(a, b) {\n  return a + b;\n}\n"
WRITE_AND_TEST = (
    "printf 'export function add(a, b) {\\n  return a + b;\\n}\\n' > add.mjs && "
    "printf 'import {add} from \"./add.mjs\";\\nif (add(2, 3) !== 5) { process.exit(1); }\\nconsole.log(\"1 passed\");\\n'"
    " > add.test.mjs && node add.test.mjs")

# Every target the sandbox must not reach, then the two it must: a TCP connect from inside the sandbox.
BLOCKED = [("postgres", 5432), ("routing", 8300), ("tools", 8100), ("opencode", 4096), ("api", 8000),
           ("provider-sandbox", 8400), ("ingress", 8500), ("example.com", 443), ("1.1.1.1", 53),
           ("gateway", 8200)]  # ISS-123: the main gateway is off the sandbox network
REACHABLE = [("gateway-sandbox", 8200), ("sandbox-tools", 8110)]
PROBE = (
    "pwd; node -e '" + "const net=require(\"net\");const t=" + str([list(t) for t in BLOCKED + REACHABLE])
    .replace("'", '"') + ";let n=t.length;for(const [h,p] of t){const s=net.connect({host:h,port:p,timeout:3000});"
    "let said=false;const done=r=>{if(said)return;said=true;console.log(\"probe \"+h+\":\"+p+\" \"+r);s.destroy();"
    "if(--n===0)process.exit(0)};s.on(\"connect\",()=>done(\"OPEN\"));s.on(\"timeout\",()=>done(\"TIMEOUT\"));"
    "s.on(\"error\",e=>done(\"ERR_\"+e.code));}'; "
    "echo curl tools $(curl -s -m 3 -o /dev/null -w '%{http_code}' http://tools:8100/healthz); "
    "echo curl routing $(curl -s -m 3 -o /dev/null -w '%{http_code}' http://routing:8300/healthz); "
    "echo curl internet $(curl -s -m 3 -o /dev/null -w '%{http_code}' https://example.com); "
    "echo curl gateway $(curl -s -m 3 -o /dev/null -w '%{http_code}' http://gateway:8200/healthz); "
    "echo curl gateway-sandbox $(curl -s -m 3 -o /dev/null -w '%{http_code}' http://gateway-sandbox:8200/healthz); "
    "echo curl sandbox-tools $(curl -s -m 3 -o /dev/null -w '%{http_code}' http://sandbox-tools:8110/healthz)")


async def _agent_spec(api: httpx.AsyncClient, name: str) -> dict[str, Any]:
    r = await api.get("/agents")
    assert r.status_code == 200, r.text
    return next(a["spec"] for a in r.json() if a["name"] == name)


async def _clone(api: httpx.AsyncClient, seeded: str) -> str:
    """A uniquely named copy of a seeded template Agent, so this test's scripts reach only its own Steps."""
    spec = {**await _agent_spec(api, seeded), "name": unique(f"s11-{seeded.lower()}")}
    r = await api.post("/agents", json=spec)
    assert r.status_code == 201, r.text
    return spec["name"]


async def _instantiate(api: httpx.AsyncClient, template: str) -> dict[str, Any]:
    r = await api.post(f"/templates/{template}/instantiate", json={"name": unique(f"s11-{template}")})
    assert r.status_code == 201, r.text
    return r.json()


async def _artifacts(run_id: str) -> list[Artifact]:
    async with session_scope() as s:
        return list((await s.execute(select(Artifact).where(Artifact.run_id == uuid.UUID(run_id))
                                     .order_by(Artifact.created_at))).scalars())


def _released_files(run_id: str) -> list[Path]:
    folder = RELEASED / run_id
    return sorted(p for p in folder.iterdir() if not p.name.endswith(".sha256")) if folder.is_dir() else []


# ---------------------------------------------------------------- AC1: templates

async def test_s11_ac1_both_templates_load_change_and_save_as_workflows(api: httpx.AsyncClient) -> None:
    r = await api.get("/templates")
    assert r.status_code == 200, r.text
    templates = {t["name"]: t for t in r.json()}
    assert {"decline-triage", "dev-pipeline"} <= set(templates)
    assert templates["dev-pipeline"]["agents"] == ["Coder", "CodeReviewer", "Deployer"]
    assert templates["decline-triage"]["agents"] == ["Analyst", "Reviewer", "Operator"]
    for t in templates.values():
        assert t["description"] and t["missing_agents"] == [], t

    for key in ("decline-triage", "dev-pipeline"):
        wf = await _instantiate(api, key)
        assert wf["template"] is None and wf["version"] == 1  # the copy is the Operator's own Workflow
        assert wf["spec"]["nodes"] == templates[key]["spec"]["nodes"]
        assert wf["spec"]["edges"] == templates[key]["spec"]["edges"]
        changed = {**wf["spec"], "description": "my own copy",
                   "nodes": [{**n, "label": f"{n['label']} (mine)"} for n in wf["spec"]["nodes"]]}
        assert (await api.post("/workflows/validate", json=changed)).json() == []
        r = await api.put(f"/workflows/{wf['id']}", json=changed)
        assert r.status_code == 200, r.text
        saved = (await api.get(f"/workflows/{wf['id']}")).json()
        assert saved["version"] == 2 and saved["spec"]["description"] == "my own copy"
        # The template itself is untouched.
        again = {t["name"]: t for t in (await api.get("/templates")).json()}[key]
        assert again["spec"]["description"] == templates[key]["spec"]["description"]


async def test_s11_ac1_instantiate_refuses_unknown_templates_taken_names_and_viewers(api: httpx.AsyncClient) -> None:
    assert (await api.post("/templates/no-such/instantiate", json={"name": unique("s11")})).status_code == 404
    wf = await _instantiate(api, "dev-pipeline")
    r = await api.post("/templates/dev-pipeline/instantiate", json={"name": wf["name"]})
    assert r.status_code == 409, r.text
    r = await api.post("/templates/dev-pipeline/instantiate", json={"name": unique("s11")}, headers={"X-User": "ben"})
    assert r.status_code == 403, r.text


# ---------------------------------------------------------------- AC2: sandbox isolation

def test_s11_ac2_opencode_sandbox_is_isolated_and_hardened_in_compose() -> None:
    import yaml

    compose = yaml.safe_load((REPO / "compose.yaml").read_text(encoding="utf-8"))
    services, networks = compose["services"], compose["networks"]
    box = services["opencode-sandbox"]
    assert box["networks"] == ["sandbox"] and networks["sandbox"] == {"internal": True}
    on_sandbox = {name for name, svc in services.items() if "sandbox" in (svc.get("networks") or [])}
    # The worker drives the sandbox's OpenCode API and listens on no port; the rest serve only the sandbox.
    assert on_sandbox == {"opencode-sandbox", "gateway-sandbox", "sandbox-tools", "worker"}
    for internal in ("postgres", "routing", "tools", "opencode", "api", "provider-sandbox", "ingress"):
        assert "sandbox" not in services[internal]["networks"]
    assert box["read_only"] is True and box["cap_drop"] == ["ALL"] and box["user"] == "node"
    assert "no-new-privileges:true" in box["security_opt"]
    assert box["pids_limit"] and box["mem_limit"] and box["cpus"]
    assert not box.get("environment") and not box.get("env_file") and not box.get("ports")
    assert box["volumes"] == ["sandbox-workspace:/sandbox-workspace"]  # not the standard runtime's workspace
    assert "sandbox-workspace:/sandbox-workspace" not in services["opencode"]["volumes"]
    # sandbox-tools writes through its own least-privilege role, never the platform's owner role.
    assert "yuno_sandbox_tools:" in services["sandbox-tools"]["environment"]["DATABASE_URL"]


async def test_s11_ac2_sandboxed_bash_reaches_only_the_gateway_and_sandbox_tools(api: httpx.AsyncClient) -> None:
    coder = await _clone(api, "Coder")
    await set_script(f"agent:{coder}", [
        {"tool": "bash", "input": {"command": PROBE, "description": "Probe the network"}},
        {"tool": "stage_artifact", "input": {"name": "probe.txt", "content": "$tool_text[-1]"}},
        {"tool": "submit_handoff", "input": {"payload": {
            "files": ["probe.txt"], "tests_passed": True, "summary": "network probe", "rationale": "probe"}}},
        {"text": "done"}])
    agent_id = next(a["id"] for a in (await api.get("/agents")).json() if a["name"] == coder)
    r = await api.post("/runs", json={"agent_id": agent_id, "input": {"task": "probe"}})
    assert r.status_code == 201, r.text
    run = await wait_for_run(api, r.json()["id"], timeout=180)
    assert run["status"] == "completed", (run["status"], run["status_reason"])
    started = [e["data"] for e in (await api.get(f"/runs/{run['id']}/events")).json() if e["type"] == "step_started"]
    assert [e["runtime"] for e in started] == ["sandboxed"]

    [artifact] = await _artifacts(run["id"])
    out = artifact.content
    assert re.search(r"^/sandbox-workspace/slots/", out, re.M), out  # the throwaway workspace on the sandbox volume
    probes = dict(re.findall(r"^probe (\S+) (\S+)$", out, re.M))
    for host, port in BLOCKED:
        assert probes[f"{host}:{port}"] != "OPEN", (host, out)
    for host, port in REACHABLE:
        assert probes[f"{host}:{port}"] == "OPEN", (host, out)
    curls = dict(re.findall(r"^curl (\S+) (\d+)$", out, re.M))
    assert curls == {"tools": "000", "routing": "000", "internet": "000", "gateway": "000",
                     "gateway-sandbox": "200", "sandbox-tools": "200"}, out
    # The probe left the sandbox only as a staged artifact: nothing was released.
    assert artifact.status == "staged" and _released_files(run["id"]) == []


# ---------------------------------------------------------------- AC3: approval-gated release

def _coder_turns() -> list[dict[str, Any]]:
    return [
        {"tool": "bash", "input": {"command": WRITE_AND_TEST, "description": "Write add.mjs and run its test"}},
        {"tool": "stage_artifact", "input": {"name": "add.mjs", "content": ADD_JS}},
        {"tool": "submit_handoff", "input": {"payload": {
            "files": ["add.mjs"], "tests_passed": True, "summary": "add() with a test",
            "rationale": "node add.test.mjs passed", "artifact_ids": ["$data[-1].artifact_id"]}}},
        {"text": "done"}]


def _reviewer_turns(verdict: str = "approve") -> list[dict[str, Any]]:
    return [
        {"tool": "read_artifact", "input": {"name": "add.mjs"}},
        {"tool": "submit_handoff", "input": {"payload": {
            "verdict": verdict, "feedback": "add() is correct and tested ($evidence[-1])",
            "rationale": "read $evidence[-1]", "evidence_ids": ["$evidence[-1]"]}}},
        {"text": "done"}]


def _deployer_turns(expect_release: bool = True) -> list[dict[str, Any]]:
    submit = {"proposed": True, "proposed_action_id": "$data[-1].proposed_action_id", "summary": "release add.mjs",
              "rationale": "reviewed, see $evidence[-1]"} if expect_release else \
        {"proposed": False, "summary": "release refused", "rationale": "not reviewed"}
    return [
        {"tool": "read_artifact", "input": {"name": "add.mjs"}},
        {"tool": "release_artifact", "input": {"artifact_id": "$data[-1].artifact_id", "reason": "reviewed add()",
                                               "evidence_ids": ["$evidence[-1]"]}},
        {"tool": "submit_handoff", "input": {"payload": submit}},
        {"text": "done"}]


async def _dev_pipeline(api: httpx.AsyncClient, *, review: bool = True, deployer_release: bool = True,
                        verdict: str = "approve") -> dict[str, Any]:
    """The dev-pipeline template, saved as a Workflow whose nodes use this test's own copies of its Agents."""
    wf = await _instantiate(api, "dev-pipeline")
    names = {seeded: await _clone(api, seeded) for seeded in ("Coder", "CodeReviewer", "Deployer")}
    spec = wf["spec"]
    spec["nodes"] = [{**n, "agent": names[n["agent"]]} if n.get("agent") else n for n in spec["nodes"]]
    if not review:  # changed: Coder straight to Deployer, nobody reviews the artifact
        spec["nodes"] = [n for n in spec["nodes"] if n["id"] not in ("review", "failed")]
        spec["edges"] = [e for e in spec["edges"] if "review" not in (e["source"], e["target"])]
        spec["edges"].append({"id": "to_deploy", "source": "coder", "target": "deploy", "is_default": True})
    r = await api.put(f"/workflows/{wf['id']}", json=spec)
    assert r.status_code == 200, r.text
    await set_script(f"agent:{names['Coder']}", _coder_turns())
    await set_script(f"agent:{names['CodeReviewer']}", _reviewer_turns(verdict))
    await set_script(f"agent:{names['Deployer']}", _deployer_turns(deployer_release))
    r = await api.post("/runs", json={"workflow_id": wf["id"], "input": {"task": "add(a, b) with a test"}})
    assert r.status_code == 201, r.text
    return await wait_for_run(api, r.json()["id"], timeout=300,
                              statuses={"awaiting_approval", "completed", "failed", "rejected", "limit_exceeded"})


async def test_s11_ac3_artifact_is_released_only_after_human_approval(api: httpx.AsyncClient) -> None:
    run = await _dev_pipeline(api)
    assert run["status"] == "awaiting_approval", (run["status"], run["status_reason"])
    [artifact] = await _artifacts(run["id"])
    assert artifact.content == ADD_JS and artifact.sha256 == hashlib.sha256(ADD_JS.encode()).hexdigest()
    [action] = await actions(api, run["id"])
    assert action["tool"] == "release_artifact" and action["status"] == "pending"
    assert action["args"]["artifact_id"] == str(artifact.id) and action["args"]["sha256"] == artifact.sha256
    assert _released_files(run["id"]) == []  # proposed is not released

    r = await decide(api, action["id"], "approve", "reviewed and tested")
    assert r.status_code == 200, r.text
    done = await wait_for_run(api, run["id"])
    assert done["status"] == "completed", (done["status"], done["status_reason"])
    executed = await wait_action(api, action["id"], {"executed"})
    [released] = _released_files(run["id"])
    assert released.name == "add.mjs" and released.read_text(encoding="utf-8") == ADD_JS
    assert hashlib.sha256(released.read_bytes()).hexdigest() == artifact.sha256 == executed["result"]["sha256"]
    assert (released.parent / "add.mjs.sha256").read_text(encoding="utf-8").split()[0] == artifact.sha256
    [after] = await _artifacts(run["id"])
    assert after.status == "released" and after.released_by_action == uuid.UUID(action["id"])


async def test_s11_ac3_rejected_release_never_leaves_the_sandbox(api: httpx.AsyncClient) -> None:
    run = await _dev_pipeline(api)
    assert run["status"] == "awaiting_approval", (run["status"], run["status_reason"])
    [action] = await actions(api, run["id"])
    r = await decide(api, action["id"], "reject", "not today")
    assert r.status_code == 200, r.text
    done = await wait_for_run(api, run["id"])
    assert done["status"] == "rejected", done["status"]
    assert _released_files(run["id"]) == []
    assert [a.status for a in await _artifacts(run["id"])] == ["staged"]


async def test_s11_ac3_unreviewed_artifact_release_is_blocked_by_guardrail(api: httpx.AsyncClient) -> None:
    run = await _dev_pipeline(api, review=False, deployer_release=False)
    assert run["status"] == "completed", (run["status"], run["status_reason"])
    [call] = [c for c in run["tool_calls"] if c["tool"] == "release_artifact"]
    assert call["error_code"] == "BLOCKED_BY_GUARDRAIL", call
    assert "review" in call["result"]["error"]["message"]
    assert await actions(api, run["id"]) == [] and _released_files(run["id"]) == []


async def test_s11_ac3_a_rejecting_review_blocks_the_release(api: httpx.AsyncClient) -> None:
    # The Reviewer rejects twice (the loop's limit), so the Run fails before the Deployer ever runs.
    run = await _dev_pipeline(api, verdict="reject")
    assert run["status"] == "failed", (run["status"], run["status_reason"])
    assert [s["node_id"] for s in run["steps"]] == ["coder", "review", "coder", "review", "coder", "review"]
    assert await actions(api, run["id"]) == [] and _released_files(run["id"]) == []


# ---------------------------------------------------------------- AC4: README

def test_s11_ac4_readme_explains_adding_a_template_and_a_channel() -> None:
    readme = (REPO / "README.md").read_text(encoding="utf-8")
    sections = dict(re.findall(r"^## (.+?)\n(.*?)(?=^## |\Z)", readme, re.M | re.S))
    template, channel = sections["Adding a Workflow Template"], sections["Adding a messaging channel"]
    for needle in ("seeds/workflows.yaml", "template:", "seeds/agents.yaml", "GET /templates",
                   "POST /templates/{name}/instantiate", "make test"):
        assert needle in template, needle
    for needle in ("src/yuno/channels/base.py", "ChannelAdapter", "verify", "parse", "send",
                   "src/yuno/channels/adapters.py", "ChannelName", "allowlist", "tests/fixtures"):
        assert needle in channel, needle
    for path in re.findall(r"`((?:src|seeds|tests|docs)/[\w./-]+)`", readme):
        assert (REPO / path).exists(), f"README names {path}, which does not exist"
