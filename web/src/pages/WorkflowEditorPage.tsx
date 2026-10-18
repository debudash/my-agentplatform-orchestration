// The Workflow builder view: palette, canvas and side panels over the state in useWorkflowEditor.
import { useMemo, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { ReactFlowProvider } from "@xyflow/react";
import Canvas, { Selection } from "../workflow/Canvas";
import {
  addAgentNode, addEndNode, elementId, problemsByElement, removeEdges, removeNodes, updateEdge, updateNode,
} from "../workflow/graph";
import { EdgePanel, LimitsPanel, NodePanel } from "../workflow/Panels";
import Palette from "../workflow/Palette";
import { parseRunInput, startWorkflowRun } from "../workflow/run";
import { useWorkflowEditor } from "../workflow/useWorkflowEditor";

function Editor() {
  const { id } = useParams();
  const [search] = useSearchParams();
  const nav = useNavigate();
  const wf = useWorkflowEditor(id, search.get("from"));
  const { spec, change, problems } = wf;
  const [selection, setSelection] = useState<Selection>(null);
  const [runInput, setRunInput] = useState("{}");
  const [runError, setRunError] = useState("");

  const agents = useMemo(() => new Map(wf.agents.map((a) => [a.name, a])), [wf.agents]);
  const byElement = useMemo(() => problemsByElement(problems), [problems]);
  const freeSpot = () => ({ x: 80 + (spec.nodes.length % 4) * 240, y: 80 + Math.floor(spec.nodes.length / 4) * 160 });
  const edge = selection?.kind === "edge" ? spec.edges?.find((e) => e.id === selection.id) : undefined;
  const node = selection?.kind === "node" ? spec.nodes.find((n) => n.id === selection.id) : undefined;

  async function save() {
    const savedId = await wf.save();
    if (savedId && id === "new") nav(`/workflows/${savedId}`, { replace: true });
  }

  async function run() {
    setRunError("");
    try {
      nav(`/runs/${await startWorkflowRun(wf.saved!.id, parseRunInput(runInput))}`);
    } catch (e) {
      setRunError((e as Error).message);
    }
  }

  return (
    <section className="wf-editor">
      <div className="wf-toolbar">
        <Link to="/workflows">← Workflows</Link>
        <input aria-label="name" placeholder="Workflow name" value={spec.name}
          onChange={(e) => change((s) => ({ ...s, name: e.target.value }))} />
        <input aria-label="description" placeholder="Description" className="grow" value={spec.description}
          onChange={(e) => change((s) => ({ ...s, description: e.target.value }))} />
        <span className={`badge ${problems.length ? "s-failed" : wf.checking ? "s-queued" : "s-completed"}`}>
          {wf.checking ? "checking…" : problems.length ? `${problems.length} problem(s)` : "valid"}
        </span>
        <button type="button" disabled={!wf.canSave} onClick={save}
          title={problems.length ? "Fix the problems first" : ""}>{wf.saved ? "Save new version" : "Save"}</button>
        <span className="meta">{wf.saved ? `v${wf.saved.version}` : "not saved"}{wf.dirty && wf.saved ? " · unsaved changes" : ""}</span>
      </div>
      {wf.message && <p className="meta">{wf.message}</p>}
      <div className="wf-body">
        <Palette agents={wf.agents} onAddAgent={(a) => change((s) => addAgentNode(s, a, freeSpot()))}
          onAddEnd={(st) => change((s) => addEndNode(s, st, freeSpot()))} />
        <Canvas spec={spec} agents={agents} problems={byElement} selection={selection} onSelect={setSelection}
          onChange={change} />
        <aside className="wf-side">
          {edge && <EdgePanel spec={spec} edge={edge} agents={agents} operators={wf.operators}
            problems={byElement.get(elementId.edge(edge.id))}
            onChange={(p) => change((s) => updateEdge(s, edge.id, p))}
            onDelete={() => { change((s) => removeEdges(s, [edge.id])); setSelection(null); }} />}
          {node && <NodePanel spec={spec} node={node} agents={agents} problems={byElement.get(elementId.node(node.id))}
            onChange={(p) => change((s) => updateNode(s, node.id, p))}
            onStart={() => change((s) => ({ ...s, start: node.id }))}
            onDelete={() => { change((s) => removeNodes(s, [node.id])); setSelection(null); }} />}
          {problems.length > 0 && (
            <div className="panel">
              <h4>Problems</h4>
              <ul className="problems">{problems.map((p, i) => {
                const target = elementId.parse(p.element);
                return <li key={i}><button type="button" className="link" disabled={!target}
                  onClick={() => target && setSelection(target)}>{p.element}</button> {p.message}</li>;
              })}</ul>
            </div>
          )}
          {wf.saved && (
            <div className="panel">
              <h4>Run v{wf.saved.version}</h4>
              <label className="wide">Run input (JSON object)
                <textarea rows={3} value={runInput} onChange={(e) => setRunInput(e.target.value)} />
              </label>
              <button type="button" disabled={wf.dirty} onClick={run}
                title={wf.dirty ? "Save first: a Run uses the saved version" : ""}>Run</button>
              {runError && <p className="error">{runError}</p>}
            </div>
          )}
          <LimitsPanel limits={spec.limits ?? {}} onChange={(limits) => change((s) => ({ ...s, limits }))} />
          {wf.versions.length > 0 && (
            <div className="panel">
              <h4>Versions</h4>
              <ul className="versions">{wf.versions.map((v) => (
                <li key={v.id}>v{v.version} · {v.created_by} · {new Date(v.created_at).toLocaleString()}</li>))}</ul>
            </div>
          )}
        </aside>
      </div>
    </section>
  );
}

export default function WorkflowEditorPage() {
  return <ReactFlowProvider><Editor /></ReactFlowProvider>;
}
