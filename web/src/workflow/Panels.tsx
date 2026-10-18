// Side panels of the Workflow editor: the selected edge, the selected node, and Workflow-level limits.
import type { Schemas } from "../api/client";
import ConditionBuilder from "./ConditionBuilder";
import { describeCondition, fieldOptions, OperatorTable } from "./conditions";
import { backEdgeIds, nodeTitle, WfEdge, WfNode, WorkflowSpec } from "./graph";

type Agent = Schemas["AgentOut"];

function Problems({ messages }: { messages?: string[] }) {
  if (!messages?.length) return null;
  return <ul className="problems">{messages.map((m) => <li key={m}>{m}</li>)}</ul>;
}

interface EdgeProps {
  spec: WorkflowSpec; edge: WfEdge; agents: Map<string, Agent>; operators: OperatorTable; problems?: string[];
  onChange: (patch: Partial<WfEdge>) => void; onDelete: () => void;
}

export function EdgePanel({ spec, edge, agents, operators, problems, onChange, onDelete }: EdgeProps) {
  const source = spec.nodes.find((n) => n.id === edge.source);
  const contract = agents.get(source?.agent ?? "")?.spec.output_contract;
  const loop = backEdgeIds(spec).has(edge.id);  // the edge the server asks to limit
  const limited = edge.max_traversals != null;
  const setDefault = (on: boolean) => {
    if (!on) return onChange({ is_default: false });
    if (edge.condition && !confirm(`A default edge has no condition. Discard "${describeCondition(edge.condition)}"?`)) return;
    onChange({ is_default: true, condition: null });
  };
  return (
    <div className="panel">
      <h4>Edge {edge.source} → {edge.target}</h4>
      <Problems messages={problems} />
      <label>Label <input value={edge.label} onChange={(e) => onChange({ label: e.target.value })} /></label>
      <label>Order <input type="number" min={0} value={edge.order}
        onChange={(e) => onChange({ order: Number(e.target.value) })} /> <span className="meta">checked lowest first</span></label>
      <label><input type="checkbox" checked={edge.is_default}
        onChange={(e) => setDefault(e.target.checked)} /> default (else)</label>
      <p className="meta">The default edge is taken when no other edge matches; every Agent node needs one.</p>
      {!edge.is_default && (
        <fieldset>
          <legend>Condition on {source?.agent ?? source?.id}'s {contract?.name ?? "output"}</legend>
          <ConditionBuilder condition={edge.condition} options={fieldOptions(contract)} operators={operators}
            onChange={(condition) => onChange({ condition })} />
        </fieldset>
      )}
      <fieldset>
        <legend>Loop limit {loop ? <span className="badge s-pending">this edge closes a loop</span> : null}</legend>
        <label><input type="checkbox" checked={limited} onChange={(e) => onChange(e.target.checked
          ? { max_traversals: 2, on_exhausted: edge.on_exhausted ?? null }
          : { max_traversals: null, on_exhausted: null })} /> limit traversals</label>
        {limited && <>
          <label>Max traversals <input type="number" min={1} max={20} value={edge.max_traversals ?? 1}
            onChange={(e) => onChange({ max_traversals: Number(e.target.value) })} /></label>
          <label>When exhausted go to
            <select value={edge.on_exhausted ?? ""} onChange={(e) => onChange({ on_exhausted: e.target.value || null })}>
              <option value="">choose…</option>
              {spec.nodes.map((n) => <option key={n.id} value={n.id}>{nodeTitle(n)}</option>)}
            </select>
          </label>
        </>}
      </fieldset>
      <button type="button" onClick={onDelete}>Delete edge</button>
    </div>
  );
}

interface NodeProps {
  spec: WorkflowSpec; node: WfNode; agents: Map<string, Agent>; problems?: string[];
  onChange: (patch: Partial<WfNode>) => void; onStart: () => void; onDelete: () => void;
}

export function NodePanel({ spec, node, agents, problems, onChange, onStart, onDelete }: NodeProps) {
  const agent = agents.get(node.agent ?? "");
  return (
    <div className="panel">
      <h4>{node.kind === "end" ? "End node" : "Agent node"} <code>{node.id}</code></h4>
      <Problems messages={problems} />
      <label>Label <input value={node.label} onChange={(e) => onChange({ label: e.target.value })} /></label>
      {node.kind === "agent" ? <>
        <p className="meta">Agent {node.agent} · contract {agent?.spec.output_contract?.name ?? "unknown"}</p>
        {spec.start === node.id ? <p><span className="badge s-active">start</span></p>
          : <button type="button" onClick={onStart}>Mark as start</button>}
      </> : (
        <label>Ends the Run as
          <select value={node.end_status ?? "completed"}
            onChange={(e) => onChange({ end_status: e.target.value as WfNode["end_status"] })}>
            <option value="completed">completed</option><option value="failed">failed</option>
            <option value="rejected">rejected</option>
          </select>
        </label>
      )}
      <button type="button" onClick={onDelete}>Delete node</button>
    </div>
  );
}

const LIMITS: [keyof Schemas["Limits"], string, number][] = [
  ["max_steps", "Max Steps", 1], ["max_wall_seconds", "Wall-clock seconds", 1],
  ["max_cost_usd", "Cost (USD)", 0.01], ["max_tokens", "Tokens", 1000],
];

export function LimitsPanel({ limits, onChange }: { limits: Schemas["Limits"]; onChange: (l: Schemas["Limits"]) => void }) {
  return (
    <div className="panel">
      <h4>Workflow limits</h4>
      <p className="meta">Blank inherits the platform default. The platform ceiling still caps these.</p>
      {LIMITS.map(([key, label, step]) => (
        <label key={key}>{label}
          <input type="number" min={step} step={step} value={limits[key] ?? ""}
            onChange={(e) => onChange({ ...limits, [key]: e.target.value === "" ? null : Number(e.target.value) })} />
        </label>))}
    </div>
  );
}
