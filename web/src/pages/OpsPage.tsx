import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api, Schemas } from "../api/client";

// The operator's view of the platform: work and decisions waiting, today's spend, model mode. Polls every 5 s.
export default function OpsPage() {
  const [ops, setOps] = useState<Schemas["OpsSummary"]>();
  const [error, setError] = useState("");
  useEffect(() => {
    const load = () => api.GET("/ops/summary").then(({ data, error: e }) => {
      setOps(data);
      setError(e ? "could not load the ops summary" : "");
    });
    load();
    const t = setInterval(load, 5000);
    return () => clearInterval(t);
  }, []);
  if (!ops) return <p>{error || "Loading…"}</p>;
  const budgetPct = Math.min(100, (ops.spend_today_usd / ops.daily_budget_usd) * 100);
  const tiles: [string, string | number, string?][] = [
    ["Queue depth", ops.queue_depth, "queued Steps"],
    ["Running", ops.runs_running, `${ops.runs_queued} queued`],
    ["Awaiting approval", ops.runs_awaiting_approval, "Runs"],
    ["Pending approvals", ops.pending_approvals, "Proposed Actions"],
    ["Pending memories", ops.pending_memories, "to review"],
    ["Spend today", `$${ops.spend_today_usd.toFixed(ops.spend_today_usd < 1 ? 4 : 2)}`, `of $${ops.daily_budget_usd.toFixed(2)} (${budgetPct.toFixed(0)}%)`],
    ["Model mode", ops.model_mode, `metered today $${ops.metered_today_usd.toFixed(4)}`],
  ];
  return (
    <section>
      <h2>Ops <small className="meta">updated {new Date(ops.generated_at).toLocaleTimeString()}{error && ` · ${error}`}</small></h2>
      <div className="ops-tiles">{tiles.map(([label, value, note]) => (
        <div key={label} className="ops-tile">
          <div className="meta">{label}</div>
          <div className={`ops-value${label === "Model mode" ? ` mode-${value}` : ""}`}>{value}</div>
          {note && <div className="meta">{note}</div>}
        </div>))}
      </div>
      <p className="meta">
        Telegram: {ops.telegram.configured ? "configured" : "not configured"} · webhook {ops.telegram.webhook_registered ? "registered" : "not registered"}
        {" · "}tracing: {ops.jaeger_url ? <a href={ops.jaeger_url} target="_blank" rel="noreferrer">Jaeger</a> : "not exported (make run-obs)"}
        {" · "}<a href="/api/metrics" target="_blank" rel="noreferrer">Prometheus metrics</a>
      </p>
      <h3>Recent terminations</h3>
      {ops.recent_terminations.length === 0 ? <p className="meta">None.</p> : (
        <table>
          <thead><tr><th>Run</th><th>Workflow</th><th>Status</th><th>Reason</th><th>Ended</th></tr></thead>
          <tbody>{ops.recent_terminations.map((t) => (
            <tr key={t.run_id}><td><Link to={`/runs/${t.run_id}`}>{t.run_id.slice(0, 8)}</Link></td><td>{t.workflow}</td>
              <td><span className={`badge s-${t.status}`}>{t.status}</span></td><td>{t.reason ?? "—"}</td>
              <td>{t.ended_at ? new Date(t.ended_at).toLocaleString() : "—"}</td></tr>))}
          </tbody>
        </table>)}
      <h3>Next schedule fires</h3>
      {ops.next_schedules.length === 0 ? <p className="meta">No enabled schedules.</p> : (
        <table>
          <thead><tr><th>Schedule</th><th>Next fire</th></tr></thead>
          <tbody>{ops.next_schedules.map((f) => (
            <tr key={f.schedule_id}><td>{f.name}</td><td>{new Date(f.next_fire_at).toLocaleString()}</td></tr>))}
          </tbody>
        </table>)}
    </section>
  );
}
