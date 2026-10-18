import { useEffect, useRef, useState } from "react";
import { useParams } from "react-router-dom";
import { api, Schemas, streamUrl, TERMINAL } from "../api/client";
import { useJaegerUrl } from "../components/jaeger";
import ApprovalsPanel from "../components/ApprovalsPanel";
import HandoffTrail from "../components/HandoffTrail";
import RoutingDecisions, { describeRoute } from "../components/RoutingDecisions";
import RunArtifacts from "../components/RunArtifacts";
import ToolCallsTable from "../components/ToolCallsTable";

type Ev = Schemas["EventOut"];

export const EVENT_TYPES = [
  "run_created", "run_started", "step_queued", "step_started", "tool_call", "model_call", "handoff", "handoff_rejected",
  "handoff_reminder", "handoff_retries_exhausted", "routed", "step_finished", "run_finished", "awaiting_approval", "limit_hit",
  "loop_exhausted", "cancel_requested", "budget_exceeded", "cassette_miss", "action_proposed",
  "action_approved", "action_rejected", "action_executed", "action_expired", "skill_loaded", "watchdog",
  "guardrail_blocked", "action_failed", "action_retry", "action_cancelled", "approval_resolved",
];

export default function RunPage() {
  const { id } = useParams();
  const [run, setRun] = useState<Schemas["RunDetail"] | null>(null);
  const [events, setEvents] = useState<Ev[]>([]);
  const [selected, setSelected] = useState<string | null>(null);
  const last = useRef(0);
  const jaeger = useJaegerUrl();
  const load = () => api.GET("/runs/{run_id}", { params: { path: { run_id: id! } } }).then(({ data }) => setRun(data ?? null));
  useEffect(() => {
    load();
    const es = new EventSource(streamUrl(id, 0));
    const onEvent = (msg: MessageEvent) => {
      const e = JSON.parse(msg.data) as Ev;
      if (!e.id || e.id <= last.current) return;
      last.current = e.id;
      setEvents((prev) => [...prev, e]);
      if (["run_started", "step_started", "step_finished", "run_finished", "handoff", "awaiting_approval", "routed", "tool_call", "model_call"].includes(e.type)) load();
    };
    EVENT_TYPES.forEach((t) => es.addEventListener(t, onEvent));
    return () => es.close();
  }, [id]);
  if (!run) return <p>Loading…</p>;
  // Evidence ID -> the latest successful tool call that produced it (calls are in time order).
  const latestCall: Record<string, string> = Object.fromEntries(
    run.tool_calls.filter((c) => c.ok && c.evidence_id).map((c) => [c.evidence_id as string, c.id]));
  const stepSeq = Object.fromEntries(run.steps.map((s) => [s.id, s.seq]));
  const cancel = () => api.POST("/runs/{run_id}/cancel", { params: { path: { run_id: id! } } }).then(load);
  return (
    <section>
      <h2>{run.workflow} <span className={`badge s-${run.status}`}>{run.status}</span> <small>{run.status_reason}</small></h2>
      <p className="meta">trace {run.trace_id}
        {jaeger && run.trace_id && <> (<a href={`${jaeger}/trace/${run.trace_id}`} target="_blank" rel="noreferrer">view trace</a>)</>}
        {" "}· {run.tokens_in + run.tokens_out} tokens · ${run.cost_usd.toFixed(4)} · by {run.triggered_by}{" "}
        {!TERMINAL.includes(run.status) && <button onClick={cancel}>Cancel</button>}
      </p>
      <p className="meta">versions used: Workflow {run.workflow_version != null ? `v${run.workflow_version}` : "-"} · Skills{" "}
        {Object.entries(run.skill_versions).map(([name, v]) => `${name} v${v}`).join(", ") || "none"}</p>
      <h3>Steps</h3>
      <table>
        <thead><tr><th>#</th><th>Node</th><th>Agent (version)</th><th>Status</th><th>Tool calls</th><th>Tokens in / out</th><th>Cost</th></tr></thead>
        <tbody>{run.steps.map((s) => (
          <tr key={s.id}><td>{s.seq}</td><td>{s.node_id}</td><td>{s.agent}{s.agent_version != null && ` v${s.agent_version}`}</td>
            <td><span className={`badge s-${s.status}`}>{s.status}</span> {s.status_reason ?? ""}</td>
            <td>{s.tool_calls}</td><td>{s.tokens_in} / {s.tokens_out}</td><td>${s.cost_usd.toFixed(4)}</td></tr>))}
        </tbody>
        <tfoot><tr><th colSpan={4}>Run total</th><th>{run.steps.reduce((n, s) => n + s.tool_calls, 0)}</th>
          <th>{run.tokens_in} / {run.tokens_out}</th><th>${run.cost_usd.toFixed(4)}</th></tr></tfoot>
      </table>
      <ApprovalsPanel runId={id!} version={events.length} />
      <h2>Decision Trace</h2>
      <h3>Handoffs <small>(the conversation between Agents)</small></h3>
      <HandoffTrail handoffs={run.handoffs} latestCall={latestCall} onSelect={setSelected} />
      <h3>Routing decisions</h3>
      <RoutingDecisions events={events} />
      <RunArtifacts runId={id!} version={events.length} />
      <h3>Tool calls</h3>
      <ToolCallsTable calls={run.tool_calls} stepSeq={stepSeq} selected={selected} />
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
    case "handoff_rejected": return (d.problems ?? []).map((p: any) => `${p.field}: ${p.problem}`).join("; ");
    case "skill_loaded": return `📘 loaded skill ${d.skill} v${d.version}`;
    case "routed": return describeRoute(d);
    case "run_finished": return `${d.status}${d.reason ? " · " + d.reason : ""}`;
    default: return JSON.stringify(d).slice(0, 160);
  }
}
