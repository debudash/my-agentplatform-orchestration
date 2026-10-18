// Pure edits on a WorkflowSpec, the single source of truth the canvas draws. No React here.
import type { Schemas } from "../api/client";

export type WorkflowSpec = Schemas["WorkflowSpec"];
export type WfNode = Schemas["Node"];
export type WfEdge = Schemas["Edge"];
export type Problem = Schemas["ValidationProblem"];
export type EndStatus = Schemas["EndStatus"];

export function emptySpec(): WorkflowSpec {
  return { name: "", description: "", nodes: [], edges: [], start: "", limits: {} };
}

/** An id matching the server's pattern (letters, digits, _ and -, at most 40), unique in `taken`. */
export function uniqueId(base: string, taken: Iterable<string>): string {
  const used = new Set(taken);
  const stem = base.toLowerCase().replace(/[^a-z0-9_-]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 32) || "n";
  if (!used.has(stem)) return stem;
  for (let i = 2; ; i++) if (!used.has(`${stem}-${i}`)) return `${stem}-${i}`;
}

export function addAgentNode(spec: WorkflowSpec, agent: string, position: { x: number; y: number }): WorkflowSpec {
  const id = uniqueId(agent, spec.nodes.map((n) => n.id));
  const node: WfNode = { id, kind: "agent", agent, label: "", position };
  return { ...spec, nodes: [...spec.nodes, node], start: spec.start || id };
}

export function addEndNode(spec: WorkflowSpec, status: EndStatus, position: { x: number; y: number }): WorkflowSpec {
  const id = uniqueId(status, spec.nodes.map((n) => n.id));
  return { ...spec, nodes: [...spec.nodes, { id, kind: "end", end_status: status, label: "", position }] };
}

/** A new edge: the first edge out of a node is its default (else) edge; later ones are checked first. */
export function connect(spec: WorkflowSpec, source: string, target: string): WorkflowSpec {
  const edges = spec.edges ?? [];
  const out = edges.filter((e) => e.source === source);
  const id = uniqueId(`e-${source}-${target}`.slice(0, 30), edges.map((e) => e.id));
  const edge: WfEdge = { id, source, target, order: out.length, is_default: out.length === 0, label: "" };
  return { ...spec, edges: [...edges, edge] };
}

export function updateNode(spec: WorkflowSpec, id: string, patch: Partial<WfNode>): WorkflowSpec {
  return { ...spec, nodes: spec.nodes.map((n) => (n.id === id ? { ...n, ...patch } : n)) };
}

export function updateEdge(spec: WorkflowSpec, id: string, patch: Partial<WfEdge>): WorkflowSpec {
  return { ...spec, edges: (spec.edges ?? []).map((e) => (e.id === id ? { ...e, ...patch } : e)) };
}

export function removeNodes(spec: WorkflowSpec, ids: string[]): WorkflowSpec {
  const gone = new Set(ids);
  return {
    ...spec,
    start: gone.has(spec.start) ? "" : spec.start,
    nodes: spec.nodes.filter((n) => !gone.has(n.id)),
    edges: (spec.edges ?? []).filter((e) => !gone.has(e.source) && !gone.has(e.target))
      .map((e) => (e.on_exhausted && gone.has(e.on_exhausted) ? { ...e, on_exhausted: null } : e)),
  };
}

export function removeEdges(spec: WorkflowSpec, ids: string[]): WorkflowSpec {
  const gone = new Set(ids);
  return { ...spec, edges: (spec.edges ?? []).filter((e) => !gone.has(e.id)) };
}

/** True when the edge closes a cycle: its target can walk back to its source. Such an edge needs a limit. */
export function closesLoop(spec: WorkflowSpec, edge: WfEdge): boolean {
  const seen = new Set<string>();
  const stack = [edge.target];
  while (stack.length) {
    const cur = stack.pop()!;
    if (cur === edge.source) return true;
    if (seen.has(cur)) continue;
    seen.add(cur);
    for (const e of spec.edges ?? []) if (e.source === cur) stack.push(e.target);
  }
  return false;
}

/** Problems grouped by element ("node:<id>", "edge:<id>", "workflow"). */
export function problemsByElement(problems: Problem[]): Map<string, string[]> {
  const out = new Map<string, string[]>();
  for (const p of problems) out.set(p.element, [...(out.get(p.element) ?? []), p.message]);
  return out;
}

interface RequestError { loc?: (string | number)[]; msg?: string }

/** Map FastAPI's request-validation errors (a malformed spec) onto the element they point at. */
export function requestErrorProblems(detail: unknown, spec: WorkflowSpec): Problem[] {
  if (!Array.isArray(detail)) return [{ element: "workflow", message: String(detail ?? "invalid request") }];
  return (detail as RequestError[]).map((d) => {
    const [, list, index, ...rest] = d.loc ?? [];
    const item = list === "nodes" ? spec.nodes[Number(index)] : list === "edges" ? spec.edges?.[Number(index)] : undefined;
    const where = rest.length ? `${rest.join(".")}: ` : "";
    if (item) return { element: `${list === "nodes" ? "node" : "edge"}:${item.id}`, message: `${where}${d.msg}` };
    return { element: "workflow", message: `${(d.loc ?? []).slice(1).join(".")}: ${d.msg}` };
  });
}
