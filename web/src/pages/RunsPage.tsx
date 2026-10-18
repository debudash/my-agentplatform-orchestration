import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api, Schemas, streamUrl } from "../api/client";

const STATUSES = ["queued", "running", "awaiting_approval", "completed", "rejected", "failed", "cancelled",
  "approval_expired", "limit_exceeded"];
const TRIGGERS = ["manual", "schedule", "eval", "api", "telegram", "simulator"];

export default function RunsPage() {
  const [runs, setRuns] = useState<Schemas["RunSummary"][]>([]);
  const [workflows, setWorkflows] = useState<Schemas["WorkflowOut"][]>([]);
  const [status, setStatus] = useState("");
  const [workflow, setWorkflow] = useState("");
  const [trigger, setTrigger] = useState("");
  const load = () => api.GET("/runs", { params: { query: {
    status: status || undefined, workflow: workflow || undefined, trigger: trigger || undefined } } })
    .then(({ data }) => setRuns(data ?? []));
  useEffect(() => { api.GET("/workflows").then(({ data }) => setWorkflows(data ?? [])); }, []);
  useEffect(() => {
    load();
    const es = new EventSource(streamUrl());
    const refresh = () => load();
    ["run_created", "run_started", "run_finished", "step_started", "awaiting_approval"].forEach((t) => es.addEventListener(t, refresh));
    return () => es.close();
  }, [status, workflow, trigger]);
  return (
    <section>
      <h2>Runs</h2>
      <p className="meta">
        <label>Status <select value={status} onChange={(e) => setStatus(e.target.value)}>
          <option value="">all</option>{STATUSES.map((x) => <option key={x}>{x}</option>)}</select></label>{" "}
        <label>Workflow <select value={workflow} onChange={(e) => setWorkflow(e.target.value)}>
          <option value="">all</option>{workflows.map((w) => <option key={w.id}>{w.name}</option>)}</select></label>{" "}
        <label>Trigger <select value={trigger} onChange={(e) => setTrigger(e.target.value)}>
          <option value="">all</option>{TRIGGERS.map((x) => <option key={x}>{x}</option>)}</select></label>
      </p>
      <table>
        <thead><tr><th>Started</th><th>Workflow</th><th>Status</th><th>Steps</th><th>Cost</th><th>Trigger</th></tr></thead>
        <tbody>{runs.map((r) => (
          <tr key={r.id}>
            <td><Link to={`/runs/${r.id}`}>{new Date(r.created_at).toLocaleString()}</Link></td>
            <td>{r.workflow}</td>
            <td><span className={`badge s-${r.status}`}>{r.status}</span> {r.status_reason ?? ""}</td>
            <td>{r.step_count}</td><td>${r.cost_usd.toFixed(4)}</td><td>{r.trigger_kind} · {r.triggered_by}</td>
          </tr>))}
        </tbody>
      </table>
    </section>
  );
}
