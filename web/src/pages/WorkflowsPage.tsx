import { useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { api, Schemas } from "../api/client";
import { startWorkflowRun } from "../workflow/run";

/** S11: pick a Workflow Template, name the copy, and open it in the editor to change it. */
function TemplatePicker({ onClose }: { onClose: () => void }) {
  const [templates, setTemplates] = useState<Schemas["TemplateOut"][]>([]);
  const [chosen, setChosen] = useState("");
  const [name, setName] = useState("");
  const [error, setError] = useState("");
  const nav = useNavigate();
  useEffect(() => { api.GET("/templates").then(({ data }) => setTemplates(data ?? [])); }, []);
  const template = templates.find((t) => t.name === chosen);
  const pick = (key: string) => {
    setChosen(key);
    setName(`${templates.find((t) => t.name === key)?.title ?? key} (mine)`);
  };
  async function create() {
    setError("");
    const { data, error: err } = await api.POST("/templates/{name}/instantiate", {
      params: { path: { name: chosen } }, body: { name } });
    if (err || !data) setError(String((err as { detail?: unknown } | undefined)?.detail ?? "could not create"));
    else nav(`/workflows/${data.id}`);
  }
  return (
    <div className="template-picker">
      <label>Template{" "}
        <select value={chosen} onChange={(e) => pick(e.target.value)}>
          <option value="">choose…</option>
          {templates.map((t) => <option key={t.name} value={t.name}>{t.title}</option>)}
        </select>
      </label>
      {template && <>
        <p className="meta">{template.description}</p>
        <p className="meta">Agents: {template.agents.join(" → ")}</p>
        {template.missing_agents.length > 0 &&
          <p className="error">Missing Agents: {template.missing_agents.join(", ")}. Create them first.</p>}
        <label>Name <input value={name} onChange={(e) => setName(e.target.value)} /></label>{" "}
        <button type="button" disabled={!name.trim() || template.missing_agents.length > 0} onClick={create}>
          Create and edit</button>
      </>}
      {" "}<button type="button" className="link" onClick={onClose}>cancel</button>
      {error && <p className="error">{error}</p>}
    </div>
  );
}

export default function WorkflowsPage() {
  const [workflows, setWorkflows] = useState<Schemas["WorkflowOut"][]>([]);
  const [picking, setPicking] = useState(false);
  const nav = useNavigate();
  const load = () => api.GET("/workflows").then(({ data }) => setWorkflows(data ?? []));
  useEffect(() => { load(); }, []);

  const run = (id: string) => startWorkflowRun(id).then((runId) => nav(`/runs/${runId}`), (e: Error) => alert(e.message));
  async function remove(w: Schemas["WorkflowOut"]) {
    if (!confirm(`Delete Workflow ${w.name}?`)) return;
    const { error } = await api.DELETE("/workflows/{workflow_id}", { params: { path: { workflow_id: w.id } } });
    if (error) alert(JSON.stringify(error)); else load();
  }

  return (
    <section>
      <h2>Workflows <button type="button" onClick={() => nav("/workflows/new")}>New workflow</button>{" "}
        <button type="button" onClick={() => setPicking(true)}>New from template</button></h2>
      {picking && <TemplatePicker onClose={() => setPicking(false)} />}
      <table>
        <thead><tr><th>Name</th><th>Agents</th><th>Description</th><th>v</th><th>Updated</th><th /></tr></thead>
        <tbody>{workflows.map((w) => (
          <tr key={w.id}>
            <td><Link to={`/workflows/${w.id}`}>{w.name}</Link> {w.template && <span className="badge">template</span>}</td>
            <td>{w.spec.nodes.filter((n) => n.kind === "agent").map((n) => n.agent).join(" → ")}</td>
            <td>{w.spec.description}</td><td>{w.version}</td><td>{new Date(w.updated_at).toLocaleString()}</td>
            <td>
              <button type="button" onClick={() => run(w.id)}>Run</button>{" "}
              <button type="button" onClick={() => nav(`/workflows/new?from=${w.id}`)}>Copy</button>{" "}
              <button type="button" onClick={() => remove(w)}>Delete</button>
            </td>
          </tr>))}
        </tbody>
      </table>
    </section>
  );
}
