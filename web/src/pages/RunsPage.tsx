import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api, Schemas, streamUrl } from "../api/client";

export default function RunsPage() {
  const [runs, setRuns] = useState<Schemas["RunSummary"][]>([]);
  const load = () => api.GET("/runs").then(({ data }) => setRuns(data ?? []));
  useEffect(() => {
    load();
    const es = new EventSource(streamUrl());
    const refresh = () => load();
    ["run_created", "run_started", "run_finished", "step_started", "awaiting_approval"].forEach((t) => es.addEventListener(t, refresh));
    return () => es.close();
  }, []);
  return (
    <section>
      <h2>Runs</h2>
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
