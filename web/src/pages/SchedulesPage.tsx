import { FormEvent, useEffect, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { api, Schemas } from "../api/client";

type Spec = Schemas["ScheduleSpec"];
const EXPR_HINT: Record<Spec["kind"], string> = {
  interval: "seconds, e.g. 900",
  cron: "e.g. 0 9 * * MON-FRI",
  once: "ISO time, or +seconds for a delay",
};
const EMPTY: Spec = { name: "", kind: "interval", expr: "900", timezone: "UTC", target_kind: "agent",
  target_id: "", catch_up: "once", enabled: true, input: {} };

function relative(iso: string | null | undefined, now: number): string {
  if (!iso) return "";
  const s = Math.round((new Date(iso).getTime() - now) / 1000);
  const a = Math.abs(s);
  const span = a < 60 ? `${a} s` : a < 3600 ? `${Math.round(a / 60)} min` : a < 86400 ? `${Math.round(a / 3600)} h`
    : `${Math.round(a / 86400)} d`;
  return s >= 0 ? `in ${span}` : `${span} ago`;
}

function when(iso: string | null | undefined, now: number) {
  if (!iso) return <span className="meta">—</span>;
  return <>{new Date(iso).toLocaleString()} <span className="meta">({relative(iso, now)})</span></>;
}

export default function SchedulesPage() {
  const [schedules, setSchedules] = useState<Schemas["ScheduleOut"][]>([]);
  const [search] = useSearchParams();
  const target = search.get("target");  // ?target= from the Agent editor
  const [agents, setAgents] = useState<Schemas["AgentOut"][]>([]);
  const [workflows, setWorkflows] = useState<Schemas["WorkflowOut"][]>([]);
  const [form, setForm] = useState<Spec>(EMPTY);
  const [inputText, setInputText] = useState("{}");
  const [editing, setEditing] = useState<string | null>(null);
  const [error, setError] = useState("");
  const [now, setNow] = useState(Date.now());
  const nav = useNavigate();

  const load = () => api.GET("/schedules").then(({ data }) => setSchedules(data ?? []));
  useEffect(() => {
    load();
    api.GET("/agents").then(({ data }) => setAgents(data ?? []));
    api.GET("/workflows").then(({ data }) => setWorkflows(data ?? []));
    const timer = setInterval(() => { setNow(Date.now()); load(); }, 5000);
    return () => clearInterval(timer);
  }, []);

  const targets = form.target_kind === "agent" ? agents : workflows;
  const set = (patch: Partial<Spec>) => setForm({ ...form, ...patch });

  function reset() {
    setEditing(null); setError(""); setInputText("{}");
    setForm({ ...EMPTY, target_id: form.target_id, target_kind: form.target_kind });
  }
  function edit(s: Schemas["ScheduleOut"]) {
    setEditing(s.id); setError(""); setInputText(JSON.stringify(s.input ?? {}, null, 2));
    setForm({ name: s.name, kind: s.kind as Spec["kind"], expr: s.expr, timezone: s.timezone,
      target_kind: s.target_kind as Spec["target_kind"], target_id: s.target_id,
      catch_up: s.catch_up as Spec["catch_up"], enabled: s.enabled, input: s.input });
  }
  async function save(e: FormEvent) {
    e.preventDefault();
    let input: Record<string, unknown>;
    try {
      input = JSON.parse(inputText || "{}");
      if (typeof input !== "object" || input === null || Array.isArray(input)) throw new Error();
    } catch {
      setError("Input must be a JSON object, e.g. {\"question\": \"status?\"}");
      return;
    }
    const body = { ...form, input };
    const { error: err } = editing
      ? await api.PUT("/schedules/{schedule_id}", { params: { path: { schedule_id: editing } }, body })
      : await api.POST("/schedules", { body });
    if (err) {
      const detail = (err as { detail?: unknown }).detail;
      setError(typeof detail === "string" ? detail : JSON.stringify(detail ?? err));
      return;
    }
    reset(); load();
  }
  async function toggle(s: Schemas["ScheduleOut"]) {
    const params = { path: { schedule_id: s.id } };
    const { error: err } = s.enabled ? await api.POST("/schedules/{schedule_id}/disable", { params })
      : await api.POST("/schedules/{schedule_id}/enable", { params });
    if (err) alert(JSON.stringify(err)); else load();
  }
  async function fireNow(id: string) {
    const { data, error: err } = await api.POST("/schedules/{schedule_id}/fire-now", { params: { path: { schedule_id: id } } });
    if (err) alert(JSON.stringify(err)); else nav(`/runs/${data!.id}`);
  }
  async function remove(id: string) {
    if (!confirm("Delete this schedule?")) return;
    const { error: err } = await api.DELETE("/schedules/{schedule_id}", { params: { path: { schedule_id: id } } });
    if (err) alert(JSON.stringify(err)); else load();
  }

  return (
    <section>
      <h2>Schedules</h2>
      {target && <p className="meta">Showing one Agent's schedules · <Link to="/schedules">show all</Link></p>}
      <table>
        <thead><tr><th>Name</th><th>Target</th><th>When</th><th>Next fire</th><th>Last fired</th><th>Enabled</th><th /></tr></thead>
        <tbody>{schedules.filter((s) => !target || s.target_id === target).map((s) => (
          <tr key={s.id}>
            <td>{s.name}</td>
            <td>{s.target_kind} · {s.target_name ?? <span className="meta">deleted</span>}</td>
            <td>{s.description} <span className="meta">catch-up: {s.catch_up}</span></td>
            <td>{s.enabled ? when(s.next_fire_at, now) : <span className="meta">disabled</span>}</td>
            <td>{when(s.last_fired_at, now)}</td>
            <td><input type="checkbox" checked={s.enabled} onChange={() => toggle(s)} aria-label="enabled" /></td>
            <td>
              <button onClick={() => fireNow(s.id)}>Fire now</button>{" "}
              <button onClick={() => edit(s)}>Edit</button>{" "}
              {!s.system && <button onClick={() => remove(s.id)}>Delete</button>}
            </td>
          </tr>))}
        </tbody>
      </table>

      <h3>{editing ? `Edit schedule ${form.name}` : "New schedule"}</h3>
      <form className="schedule-form" onSubmit={save}>
        <label>Name <input required value={form.name} onChange={(e) => set({ name: e.target.value })} /></label>
        <label>Target
          <select value={form.target_kind} onChange={(e) => set({ target_kind: e.target.value as Spec["target_kind"], target_id: "" })}>
            <option value="agent">Agent</option><option value="workflow">Workflow</option>
          </select>
          <select required value={form.target_id} onChange={(e) => set({ target_id: e.target.value })}>
            <option value="">choose…</option>
            {targets.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}
          </select>
        </label>
        <label>Kind
          <select value={form.kind} onChange={(e) => set({ kind: e.target.value as Spec["kind"] })}>
            <option value="interval">interval</option><option value="cron">cron</option><option value="once">once</option>
          </select>
        </label>
        <label>Expression <input required value={form.expr} placeholder={EXPR_HINT[form.kind]}
          onChange={(e) => set({ expr: e.target.value })} /> <span className="meta">{EXPR_HINT[form.kind]}</span></label>
        <label>Timezone <input value={form.timezone} onChange={(e) => set({ timezone: e.target.value })} /></label>
        <label>Missed fires
          <select value={form.catch_up} onChange={(e) => set({ catch_up: e.target.value as Spec["catch_up"] })}>
            <option value="once">catch up once</option><option value="skip">skip</option>
          </select>
        </label>
        <label className="wide">Input (JSON)
          <textarea rows={3} value={inputText} onChange={(e) => setInputText(e.target.value)} />
        </label>
        <button type="submit">{editing ? "Save" : "Create"}</button>
        {editing && <button type="button" onClick={reset}>Cancel</button>}
        {error && <p className="error">{error}</p>}
      </form>
    </section>
  );
}
