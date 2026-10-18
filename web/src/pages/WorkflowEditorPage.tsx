// The Workflow builder: palette, canvas and side panels over one WorkflowSpec, validated live by the server.
import { useEffect, useMemo, useRef, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { ReactFlowProvider } from "@xyflow/react";
import { api, Schemas } from "../api/client";
import Canvas, { Selection } from "../workflow/Canvas";
import {
  addAgentNode, addEndNode, emptySpec, Problem, problemsByElement, removeEdges, removeNodes, requestErrorProblems,
  updateEdge, updateNode, WorkflowSpec,
} from "../workflow/graph";
import { EdgePanel, LimitsPanel, NodePanel } from "../workflow/Panels";
import Palette from "../workflow/Palette";

type Saved = { id: string; version: number } | null;

/** Turn an API error body into problems: catalog 422s carry `problems`, request-validation 422s carry `detail`. */
function errorProblems(err: unknown, spec: WorkflowSpec): Problem[] {
  const body = err as { problems?: Problem[]; detail?: unknown };
  if (body.problems?.length) return body.problems;
  return requestErrorProblems(body.detail, spec);
}

function Editor() {
  const { id } = useParams();
  const [search] = useSearchParams();
  const nav = useNavigate();
  const [spec, setSpec] = useState<WorkflowSpec>(emptySpec());
  const [saved, setSaved] = useState<Saved>(null);
  const [savedJson, setSavedJson] = useState("");
  const [agents, setAgents] = useState<Schemas["AgentOut"][]>([]);
  const [versions, setVersions] = useState<Schemas["WorkflowVersionOut"][]>([]);
  const [problems, setProblems] = useState<Problem[]>([]);
  const [validatedJson, setValidatedJson] = useState("");
  const [selection, setSelection] = useState<Selection>(null);
  const [message, setMessage] = useState("");
  const latest = useRef(0);

  useEffect(() => { api.GET("/agents").then(({ data }) => setAgents(data ?? [])); }, []);
  useEffect(() => {
    const source = id && id !== "new" ? id : search.get("from");
    if (!source) return;
    api.GET("/workflows/{workflow_id}", { params: { path: { workflow_id: source } } }).then(({ data }) => {
      if (!data) return;
      if (id === "new") {  // copy of a template or another Workflow, saved as a new one
        setSpec({ ...data.spec, name: `${data.spec.name} (copy)` });
      } else {
        setSpec(data.spec); setSaved({ id: data.id, version: data.version }); setSavedJson(JSON.stringify(data.spec));
      }
    });
    if (id && id !== "new") {
      api.GET("/workflows/{workflow_id}/versions", { params: { path: { workflow_id: id } } })
        .then(({ data }) => setVersions(data ?? []));
    }
  }, [id, search]);

  const json = useMemo(() => JSON.stringify(spec), [spec]);
  useEffect(() => {  // live validation, debounced; stale answers are dropped
    const ticket = ++latest.current;
    const timer = setTimeout(async () => {
      const { data, error } = await api.POST("/workflows/validate", { body: spec });
      if (ticket !== latest.current) return;
      setProblems(error ? errorProblems(error, spec) : data ?? []);
      setValidatedJson(json);
    }, 400);
    return () => clearTimeout(timer);
  }, [json]);

  const byName = useMemo(() => new Map(agents.map((a) => [a.name, a])), [agents]);
  const byElement = useMemo(() => problemsByElement(problems), [problems]);
  const dirty = json !== savedJson;
  const canSave = dirty && validatedJson === json && problems.length === 0;
  const change = (update: (s: WorkflowSpec) => WorkflowSpec) => setSpec((s) => update(s));
  const freeSpot = () => ({ x: 80 + (spec.nodes.length % 4) * 240, y: 80 + Math.floor(spec.nodes.length / 4) * 160 });

  async function save() {
    setMessage("");
    const { data, error, response } = saved
      ? await api.PUT("/workflows/{workflow_id}", { params: { path: { workflow_id: saved.id } }, body: spec })
      : await api.POST("/workflows", { body: spec });
    if (error) {
      if (response.status === 422) setProblems(errorProblems(error, spec));
      else setMessage(String((error as { detail?: unknown }).detail ?? response.statusText));
      return;
    }
    setSaved({ id: data.id, version: data.version }); setSavedJson(JSON.stringify(data.spec)); setSpec(data.spec);
    setMessage(`Saved version ${data.version}.`);
    if (!saved) nav(`/workflows/${data.id}`, { replace: true });
    else api.GET("/workflows/{workflow_id}/versions", { params: { path: { workflow_id: data.id } } })
      .then(({ data: v }) => setVersions(v ?? []));
  }

  async function run() {
    if (!saved) return;
    const { data, error } = await api.POST("/runs", { body: { workflow_id: saved.id, input: {} } });
    if (error) setMessage(JSON.stringify(error)); else nav(`/runs/${data.id}`);
  }

  const edge = selection?.kind === "edge" ? spec.edges?.find((e) => e.id === selection.id) : undefined;
  const node = selection?.kind === "node" ? spec.nodes.find((n) => n.id === selection.id) : undefined;

  return (
    <section className="wf-editor">
      <div className="wf-toolbar">
        <Link to="/workflows">← Workflows</Link>
        <input aria-label="name" placeholder="Workflow name" value={spec.name}
          onChange={(e) => change((s) => ({ ...s, name: e.target.value }))} />
        <input aria-label="description" placeholder="Description" className="grow" value={spec.description}
          onChange={(e) => change((s) => ({ ...s, description: e.target.value }))} />
        <span className={`badge ${problems.length ? "s-failed" : validatedJson === json ? "s-completed" : "s-queued"}`}>
          {validatedJson !== json ? "checking…" : problems.length ? `${problems.length} problem(s)` : "valid"}
        </span>
        <button type="button" disabled={!canSave} onClick={save}
          title={problems.length ? "Fix the problems first" : ""}>{saved ? "Save new version" : "Save"}</button>
        <button type="button" disabled={!saved || dirty} onClick={run} title={dirty ? "Save first" : ""}>Run</button>
        <span className="meta">{saved ? `v${saved.version}` : "not saved"}{dirty && saved ? " · unsaved changes" : ""}</span>
      </div>
      {message && <p className="meta">{message}</p>}
      <div className="wf-body">
        <Palette agents={agents} onAddAgent={(a) => change((s) => addAgentNode(s, a, freeSpot()))}
          onAddEnd={(st) => change((s) => addEndNode(s, st, freeSpot()))} />
        <Canvas spec={spec} agents={byName} problems={byElement} selection={selection} onSelect={setSelection}
          onChange={change} />
        <aside className="wf-side">
          {edge && <EdgePanel spec={spec} edge={edge} agents={byName} problems={byElement.get(`edge:${edge.id}`)}
            onChange={(p) => change((s) => updateEdge(s, edge.id, p))}
            onDelete={() => { change((s) => removeEdges(s, [edge.id])); setSelection(null); }} />}
          {node && <NodePanel spec={spec} node={node} agents={byName} problems={byElement.get(`node:${node.id}`)}
            onChange={(p) => change((s) => updateNode(s, node.id, p))}
            onStart={() => change((s) => ({ ...s, start: node.id }))}
            onDelete={() => { change((s) => removeNodes(s, [node.id])); setSelection(null); }} />}
          {problems.length > 0 && (
            <div className="panel">
              <h4>Problems</h4>
              <ul className="problems">{problems.map((p, i) => {
                const [kind, elementId] = p.element.split(":");
                const pick = kind === "node" || kind === "edge"
                  ? () => setSelection({ kind, id: elementId }) : undefined;
                return <li key={i}><button type="button" className="link" onClick={pick} disabled={!pick}>
                  {p.element}</button> {p.message}</li>;
              })}</ul>
            </div>
          )}
          <LimitsPanel limits={spec.limits ?? {}} onChange={(limits) => change((s) => ({ ...s, limits }))} />
          {versions.length > 0 && (
            <div className="panel">
              <h4>Versions</h4>
              <ul className="versions">{versions.map((v) => (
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
