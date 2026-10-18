import { useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { api, Schemas } from "../api/client";

export default function WorkflowsPage() {
  const [workflows, setWorkflows] = useState<Schemas["WorkflowOut"][]>([]);
  const nav = useNavigate();
  const load = () => api.GET("/workflows").then(({ data }) => setWorkflows(data ?? []));
  useEffect(() => { load(); }, []);

  async function run(id: string) {
    const { data, error } = await api.POST("/runs", { body: { workflow_id: id, input: {} } });
    if (error) alert(JSON.stringify(error)); else nav(`/runs/${data!.id}`);
  }
  async function remove(w: Schemas["WorkflowOut"]) {
    if (!confirm(`Delete Workflow ${w.name}?`)) return;
    const { error } = await api.DELETE("/workflows/{workflow_id}", { params: { path: { workflow_id: w.id } } });
    if (error) alert(JSON.stringify(error)); else load();
  }

  return (
    <section>
      <h2>Workflows <button type="button" onClick={() => nav("/workflows/new")}>New workflow</button></h2>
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
