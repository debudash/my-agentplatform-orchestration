import { useEffect, useRef, useState } from "react";
import { useParams } from "react-router-dom";
import { api, Schemas, streamUrl, TERMINAL } from "../api/client";
import ApprovalsPanel from "../components/ApprovalsPanel";

type Ev = Schemas["EventOut"];

export const EVENT_TYPES = [
  "run_created", "step_queued", "step_started", "tool_call", "model_call", "handoff", "handoff_rejected",
  "handoff_reminder", "routed", "step_finished", "run_finished", "awaiting_approval", "limit_hit",
  "loop_exhausted", "cancel_requested", "budget_exceeded", "cassette_miss", "action_proposed",
  "action_approved", "action_rejected", "action_executed", "action_expired", "skill_loaded", "watchdog",
  "guardrail_blocked", "action_failed", "action_retry", "action_cancelled", "approval_resolved",
];

export default function RunPage() {
  const { id } = useParams();
  const [run, setRun] = useState<Schemas["RunDetail"] | null>(null);
  const [events, setEvents] = useState<Ev[]>([]);
  const last = useRef(0);
  const load = () => api.GET("/runs/{run_id}", { params: { path: { run_id: id! } } }).then(({ data }) => setRun(data ?? null));
  useEffect(() => {
    load();
    const es = new EventSource(streamUrl(id, 0));
    const onEvent = (msg: MessageEvent) => {
      const e = JSON.parse(msg.data) as Ev;
      if (!e.id || e.id <= last.current) return;
      last.current = e.id;
      setEvents((prev) => [...prev, e]);
      if (["step_finished", "run_finished", "handoff", "awaiting_approval", "routed", "tool_call"].includes(e.type)) load();
    };
    EVENT_TYPES.forEach((t) => es.addEventListener(t, onEvent));
    return () => es.close();
  }, [id]);
  if (!run) return <p>Loading…</p>;
  const cancel = () => api.POST("/runs/{run_id}/cancel", { params: { path: { run_id: id! } } }).then(load);
  return (
    <section>
      <h2>{run.workflow} <span className={`badge s-${run.status}`}>{run.status}</span> <small>{run.status_reason}</small></h2>
      <p className="meta">trace {run.trace_id} · {run.tokens_in + run.tokens_out} tokens · ${run.cost_usd.toFixed(4)} · by {run.triggered_by}{" "}
        {!TERMINAL.includes(run.status) && <button onClick={cancel}>Cancel</button>}
      </p>
      <h3>Steps</h3>
      <table>
        <thead><tr><th>#</th><th>Node</th><th>Agent</th><th>Status</th><th>Tool calls</th><th>Tokens</th><th>Cost</th></tr></thead>
        <tbody>{run.steps.map((s) => (
          <tr key={s.id}><td>{s.seq}</td><td>{s.node_id}</td><td>{s.agent}</td>
            <td><span className={`badge s-${s.status}`}>{s.status}</span> {s.status_reason ?? ""}</td>
            <td>{s.tool_calls}</td><td>{s.tokens_in + s.tokens_out}</td><td>${s.cost_usd.toFixed(4)}</td></tr>))}
        </tbody>
      </table>
      <ApprovalsPanel runId={id!} version={events.length} />
      <h3>Event Log <small>(live)</small></h3>
      <ol className="events">{events.map((e) => (
        <li key={e.id}><code>{new Date(e.created_at).toLocaleTimeString()}</code> <b>{e.type}</b> <span>{summarise(e)}</span></li>))}
      </ol>
    </section>
  );
}

export function summarise(e: Ev): string {
  const d = e.data as Record<string, any>;
  switch (e.type) {
    case "tool_call":
      return `${d.tool} ${d.ok ? "ok" : "error " + d.error?.code} ${d.evidence_id ?? ""}${d.injection_suspected ? " ⚠ injection suspected" : ""}`;
    case "model_call":
      return `${d.model} (${d.mode}) ${d.tokens_in}→${d.tokens_out} tok $${Number(d.cost_usd).toFixed(5)}`;
    case "handoff": return `${d.agent} → ${d.contract}`;
    case "routed": return `${d.from} —${d.edge}→ ${d.to}${d.max ? ` (loop ${d.loop}/${d.max})` : ""}`;
    case "run_finished": return `${d.status}${d.reason ? " · " + d.reason : ""}`;
    default: return JSON.stringify(d).slice(0, 160);
  }
}
