"""S2/S7 unit tests: argument canonicalisation and hashing, the routing guardrails, localhost-only ports."""

import re
from pathlib import Path

import pytest
import yaml

from yuno.domain.models import (
    APPROVAL_FIELD,
    AgentSpec,
    Condition,
    Edge,
    EndStatus,
    Node,
    Predicate,
    RoutingChange,
    WorkflowSpec,
)
from yuno.executor.proposals import args_hash, canonical_args, idempotency_key
from yuno.orchestrator.validation import validate_workflow
from yuno.tools.guardrails import routing_guardrail

ROOT = Path(__file__).parents[2]


def _change(**kw) -> RoutingChange:  # noqa: ANN003
    base = {"merchant": "M-01", "from_provider": "PRV_B", "to_provider": "PRV_A", "pct": 20}
    return RoutingChange(**{**base, **kw})


def test_s2_canonical_args_ignore_key_order_and_number_form() -> None:
    a = canonical_args(_change(pct=20))
    b = canonical_args(RoutingChange.model_validate(
        {"pct": 20.0, "to_provider": "PRV_A", "from_provider": "PRV_B", "merchant": "M-01"}))
    assert a == b
    assert args_hash(a) == args_hash(b)
    assert re.fullmatch(r"[0-9a-f]{64}", args_hash(a))


def test_s2_hash_changes_with_any_argument() -> None:
    base = args_hash(canonical_args(_change()))
    assert args_hash(canonical_args(_change(pct=21))) != base
    assert args_hash(canonical_args(_change(merchant="M-02"))) != base


def test_s2_idempotency_key_derives_from_run_step_and_hash() -> None:
    h = args_hash(canonical_args(_change()))
    run, step = "11111111-1111-1111-1111-111111111111", "33333333-3333-3333-3333-333333333333"
    k1 = idempotency_key(run, step, h)
    assert k1 == idempotency_key(run, step, h)
    assert k1 != idempotency_key("22222222-2222-2222-2222-222222222222", step, h)
    assert k1 != idempotency_key(run, "44444444-4444-4444-4444-444444444444", h)  # ISS-034: one per Step
    assert len(k1) == 64


@pytest.mark.parametrize(("kw", "merchants", "fragment"), [
    ({"pct": 80}, set(), "50"),
    ({"to_provider": "PRV_X"}, set(), "blocked"),
    ({"to_provider": "PRV_B"}, set(), "same"),
    ({"merchant": "M-06"}, {"M-01", "M-02", "M-03", "M-04", "M-05"}, "Merchants"),
])
def test_s2_ac7_guardrail_refusals(kw: dict, merchants: set[str], fragment: str) -> None:
    refusal = routing_guardrail(_change(**kw), merchants, max_pct=50, blocked={"PRV_X"}, max_merchants=5)
    assert refusal is not None and fragment in refusal


def test_s2_ac7_guardrail_allows_a_merchant_already_in_the_run() -> None:
    merchants = {"M-01", "M-02", "M-03", "M-04", "M-05"}
    assert routing_guardrail(_change(), merchants, max_pct=50, blocked={"PRV_X"}, max_merchants=5) is None


def _wf(field: str) -> WorkflowSpec:
    return WorkflowSpec(name="w", start="op", nodes=[
        Node(id="op", agent="Op"), Node(id="done", kind="end", end_status=EndStatus.completed),
        Node(id="no", kind="end", end_status=EndStatus.rejected)], edges=[
        Edge(id="rej", source="op", target="no",
             condition=Condition(predicates=[Predicate(field=field, op="==", value="rejected")])),
        Edge(id="ok", source="op", target="done", is_default=True)])


def test_s2_approval_field_is_allowed_only_after_a_proposing_agent() -> None:
    proposer = AgentSpec(name="Op", tools=["propose_routing_change"])
    plain = AgentSpec(name="Op", tools=["query_declines"])
    assert validate_workflow(_wf(APPROVAL_FIELD), {"Op": proposer}) == []
    assert validate_workflow(_wf(APPROVAL_FIELD), {"Op": plain})


def test_s2_a_proposing_node_needs_a_rejection_edge() -> None:
    proposer = AgentSpec(name="Op", tools=["propose_routing_change"])
    spec = _wf(APPROVAL_FIELD)
    spec.edges = [e for e in spec.edges if e.id != "rej"]
    spec.nodes = [n for n in spec.nodes if n.id != "no"]
    problems = validate_workflow(spec, {"Op": proposer})
    assert [(p.element, "approval == rejected" in p.message) for p in problems] == [("node:op", True)]


def test_s2_seeded_decline_triage_is_valid() -> None:
    from yuno.seed import load_yaml

    agents = {a["name"]: AgentSpec.model_validate(a) for a in load_yaml("agents.yaml")}
    for raw in load_yaml("workflows.yaml"):
        raw.pop("template", None)
        assert validate_workflow(WorkflowSpec.model_validate(raw), agents) == [], raw["name"]


def test_s7_ac4_api_and_web_publish_only_on_localhost() -> None:
    compose = yaml.safe_load((ROOT / "compose.yaml").read_text(encoding="utf-8"))
    published = {name: svc.get("ports", []) for name, svc in compose["services"].items() if svc.get("ports")}
    assert {"api", "web"} <= published.keys()
    for name, ports in published.items():
        for port in ports:
            assert str(port).startswith("127.0.0.1:"), f"{name} publishes {port} beyond localhost"
    assert "routing" in compose["services"] and not compose["services"]["routing"].get("ports")


def test_s2_only_the_routing_service_holds_its_database_url() -> None:
    compose = yaml.safe_load((ROOT / "compose.yaml").read_text(encoding="utf-8"))
    holders = {name for name, svc in compose["services"].items()
               if "ROUTING_DATABASE_URL" in (svc.get("environment") or {})}
    assert holders == {"routing"}  # the platform changes routing only through its API, with an idempotency key


def test_s7_ac4_tunnel_targets_only_the_ingress_port() -> None:
    script = (ROOT / "scripts" / "tunnel.sh").read_text(encoding="utf-8")
    targets = re.findall(r"--url\s+\"?(http[^\s\"]+)", script)
    assert targets == ["http://127.0.0.1:${port}"]
    assert 'port="${INGRESS_PORT:-8500}"' in script
    for other in ("API_PORT", "WEB_PORT", "8700", "8780"):
        assert other not in script
