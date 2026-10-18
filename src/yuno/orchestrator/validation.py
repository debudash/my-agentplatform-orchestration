"""Workflow validation at save time: a broken Workflow can never be saved, so it can never run."""

from dataclasses import dataclass
from typing import Any

from yuno.domain.models import AgentSpec, Edge, FieldType, Op, Predicate, WorkflowSpec

_NUMERIC_OPS = {Op.lt, Op.le, Op.gt, Op.ge}


@dataclass
class Problem:
    element: str  # "node:<id>", "edge:<id>" or "workflow"
    message: str


def _contract_field_type(agent: AgentSpec, path: str) -> FieldType | str | None:
    head = path.split(".")[0]
    # ISS-013: evidence_ids returned `list` before the `.length` check, so `evidence_ids.length > 1` was refused
    # as "needs a number field" although the editor offers it and the interpreter evaluates it. Every Handoff
    # carries evidence_ids, so it is resolved like a contract list field and `.length` applies to it too.
    f_type = FieldType.list if head == "evidence_ids" else getattr(agent.output_contract.field(head), "type", None)
    if f_type is None:
        return None
    if path.endswith(".length"):
        return "length"
    return f_type


def _scalar_fits(ftype: FieldType | str, value: Any) -> bool:
    if ftype in (FieldType.number, "length"):
        return isinstance(value, int | float) and not isinstance(value, bool)
    if ftype == FieldType.boolean:
        return isinstance(value, bool)
    if ftype == FieldType.text:
        return isinstance(value, str)
    return True


def _value_fits(ftype: FieldType | str, p: Predicate) -> bool:
    if p.op in (Op.is_empty, Op.not_empty):
        return True
    if p.op == Op.in_:
        return isinstance(p.value, list) and bool(p.value) and all(_scalar_fits(ftype, v) for v in p.value)
    return _scalar_fits(ftype, p.value)


def back_edges(roots: list[str], outgoing: dict[str, list[Edge]]) -> list[Edge]:
    """Depth-first from each root in turn: an edge to a node still on the walk's path closes a loop."""
    on_path: set[str] = set()
    done: set[str] = set()
    found: list[Edge] = []

    def walk(node: str) -> None:
        on_path.add(node)
        for e in outgoing.get(node, ()):
            if e.target in on_path:
                found.append(e)
            elif e.target not in done:
                walk(e.target)
        on_path.discard(node)
        done.add(node)

    for root in roots:
        if root not in done:
            walk(root)
    return found


def validate_workflow(spec: WorkflowSpec, agents: dict[str, AgentSpec]) -> list[Problem]:
    problems: list[Problem] = []
    nodes = {n.id: n for n in spec.nodes}
    if len(nodes) != len(spec.nodes):
        problems.append(Problem("workflow", "node ids must be unique"))
    if not spec.start:
        problems.append(Problem("workflow", "mark one Agent node as the start"))
    elif spec.start not in nodes:
        problems.append(Problem("workflow", f"start node {spec.start!r} does not exist"))
    elif nodes[spec.start].kind != "agent":
        problems.append(Problem(f"node:{spec.start}", "start node must be an Agent"))
    if not any(n.kind == "end" for n in spec.nodes):
        problems.append(Problem("workflow", "a Workflow needs at least one end node"))

    for n in spec.nodes:
        if n.kind == "agent":
            if not n.agent:
                problems.append(Problem(f"node:{n.id}", "agent node has no Agent"))
            elif n.agent not in agents:
                problems.append(Problem(f"node:{n.id}", f"Agent {n.agent!r} does not exist"))
        elif n.end_status is None:
            problems.append(Problem(f"node:{n.id}", "end node needs an end status"))

    outgoing: dict[str, list] = {n.id: [] for n in spec.nodes}
    for e in spec.edges:
        if e.source not in nodes:
            problems.append(Problem(f"edge:{e.id}", f"source {e.source!r} does not exist"))
            continue
        if e.target not in nodes:
            problems.append(Problem(f"edge:{e.id}", f"target {e.target!r} does not exist"))
        if nodes[e.source].kind == "end":
            problems.append(Problem(f"edge:{e.id}", "end nodes cannot have outgoing edges"))
        outgoing[e.source].append(e)
        if e.on_exhausted is not None and e.on_exhausted not in nodes:
            problems.append(Problem(f"edge:{e.id}", f"on_exhausted target {e.on_exhausted!r} does not exist"))
        source_agent = agents.get(nodes[e.source].agent or "")
        if e.condition and source_agent:
            for p in e.condition.predicates:
                ftype = _contract_field_type(source_agent, p.field)
                if ftype is None:
                    problems.append(Problem(f"edge:{e.id}", f"field {p.field!r} is not in "
                                            f"{source_agent.output_contract.name} (Agent {source_agent.name})"))
                elif p.op in _NUMERIC_OPS and ftype not in (FieldType.number, "length"):
                    problems.append(Problem(f"edge:{e.id}", f"operator {p.op.value} needs a number field"))
                elif ftype == FieldType.enum and p.op in (Op.eq, Op.ne):
                    allowed = source_agent.output_contract.field(p.field.split(".")[0]).enum_values  # type: ignore[union-attr]
                    if p.value not in allowed:
                        problems.append(Problem(f"edge:{e.id}", f"{p.value!r} is not one of {allowed}"))
                # ISS-010: `in` on an enum field saved with values outside enum_values, so the edge could
                # silently never match. Only == and != were checked. Every listed value must be allowed.
                elif ftype == FieldType.enum and p.op == Op.in_:
                    allowed = source_agent.output_contract.field(p.field.split(".")[0]).enum_values  # type: ignore[union-attr]
                    if not isinstance(p.value, list) or not p.value:
                        problems.append(Problem(f"edge:{e.id}", "operator in needs a list of values"))
                    else:
                        for bad in (v for v in p.value if v not in allowed):
                            problems.append(Problem(f"edge:{e.id}", f"{bad!r} is not one of {allowed}"))
                # ISS-011: a value of the wrong type (`confidence < "high"`, `proposed == "yes"`) saved, and the
                # interpreter then quietly never matched. Values were never checked against the field type.
                elif not _value_fits(ftype, p):
                    kind = "number" if ftype == "length" else str(ftype)
                    problems.append(Problem(f"edge:{e.id}", f"value {p.value!r} does not fit {kind} field {p.field!r}"))

    for node_id, edges in outgoing.items():
        if nodes[node_id].kind != "agent":
            continue
        if not edges:
            problems.append(Problem(f"node:{node_id}", "agent node has no outgoing edge"))
        elif not any(e.is_default or e.condition is None for e in edges):
            problems.append(Problem(f"node:{node_id}", "needs a default edge so every outcome has a next step"))

    adjacency: dict[str, set[str]] = {n: set() for n in nodes}
    for e in spec.edges:
        if e.source in adjacency and e.target in nodes:
            adjacency[e.source].add(e.target)

    # Loops: every cycle must pass through at least one edge with a traversal limit, so removing the
    # limited edges must leave the graph acyclic. Report the unlimited edges that close a cycle.
    unlimited: dict[str, list] = {n: [] for n in nodes}
    for e in spec.edges:
        if e.source in nodes and e.target in nodes and e.max_traversals is None:
            unlimited[e.source].append(e)

    def reaches_unlimited(start: str, goal: str) -> bool:
        seen, stack = set(), [start]
        while stack:
            cur = stack.pop()
            if cur == goal:
                return True
            if cur not in seen:
                seen.add(cur)
                stack.extend(x.target for x in unlimited.get(cur, ()))
        return False

    # ISS-014: the edge blamed was the one whose target came earlier in `nodes[]`, i.e. canvas drop order, so
    # with the Reviewer dropped first the forward Analyst -> Reviewer edge was flagged. The edge to limit is the
    # back edge in graph order: walking from the start, the edge that returns to a node still being walked.
    order = [spec.start] if spec.start in nodes else []
    for e in back_edges(order + [n.id for n in spec.nodes], unlimited):
        problems.append(Problem(f"edge:{e.id}", "this edge closes a loop with no limit; set max_traversals"))
    for e in spec.edges:
        if e.max_traversals is not None and e.on_exhausted is None:
            problems.append(Problem(f"edge:{e.id}", "loop edge needs an on_exhausted target"))
        # ISS-012: on_exhausted could point back into the loop (e.g. at the loop edge's own target), so an
        # exhausted loop kept going until the Run hit max_steps. If on_exhausted can reach the edge's source
        # again without passing another limited edge, the limit bounds nothing, so it is refused.
        elif e.max_traversals is not None and e.on_exhausted in nodes and e.source in nodes \
                and reaches_unlimited(e.on_exhausted, e.source):
            problems.append(Problem(f"edge:{e.id}", "on_exhausted leads back into the loop; send it to a node "
                                                    "outside the loop, such as a failed end node"))

    if spec.start in nodes:
        reachable, stack = set(), [spec.start]
        while stack:
            cur = stack.pop()
            if cur in reachable:
                continue
            reachable.add(cur)
            stack.extend(adjacency.get(cur, ()))
            stack.extend(e.on_exhausted for e in spec.edges if e.source == cur and e.on_exhausted)
        for n in spec.nodes:
            if n.id not in reachable:
                problems.append(Problem(f"node:{n.id}", "node is unreachable from the start"))
    return problems
