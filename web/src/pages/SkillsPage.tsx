import { FormEvent, useEffect, useState } from "react";
import { api, Schemas } from "../api/client";

type Spec = Schemas["SkillSpec"];
type Problem = Schemas["ValidationProblem"];
const EMPTY: Spec = { name: "", description: "", body: "" };

function problemsOf(err: unknown): Problem[] {
  const e = err as { detail?: unknown; problems?: Problem[] };
  if (e.problems?.length) return e.problems;
  const detail = typeof e.detail === "string" ? e.detail : JSON.stringify(e.detail ?? err);
  return [{ element: "skill", message: detail }];
}

export default function SkillsPage() {
  const [skills, setSkills] = useState<Schemas["SkillOut"][]>([]);
  const [form, setForm] = useState<Spec>(EMPTY);
  const [editing, setEditing] = useState<string | null>(null);
  const [check, setCheck] = useState<Schemas["SkillCheck"]>({ tools_mentioned: [], problems: [] });
  const [saveProblems, setSaveProblems] = useState<Problem[]>([]);
  const [versions, setVersions] = useState<Schemas["SkillVersionOut"][]>([]);

  const load = () => api.GET("/skills").then(({ data }) => setSkills(data ?? []));
  useEffect(() => { load(); }, []);
  useEffect(() => {  // live: detected Tools and what would block saving
    if (!form.name || !form.description || !form.body) { setCheck({ tools_mentioned: [], problems: [] }); return; }
    const t = setTimeout(() => api.POST("/skills/validate", { body: form }).then(({ data }) => data && setCheck(data)), 300);
    return () => clearTimeout(t);
  }, [form]);

  const set = (patch: Partial<Spec>) => { setForm({ ...form, ...patch }); setSaveProblems([]); };
  function reset() { setEditing(null); setForm(EMPTY); setSaveProblems([]); setVersions([]); }
  async function edit(s: Schemas["SkillOut"]) {
    setEditing(s.id); setSaveProblems([]);
    setForm({ name: s.name, description: s.description, body: s.body });
    const { data } = await api.GET("/skills/{skill_id}/versions", { params: { path: { skill_id: s.id } } });
    setVersions(data ?? []);
  }
  async function save(e: FormEvent) {
    e.preventDefault();
    const { error } = editing
      ? await api.PUT("/skills/{skill_id}", { params: { path: { skill_id: editing } }, body: form })
      : await api.POST("/skills", { body: form });
    if (error) { setSaveProblems(problemsOf(error)); return; }
    reset(); load();
  }
  async function remove(id: string) {
    if (!confirm("Delete this skill and all its versions?")) return;
    const { error } = await api.DELETE("/skills/{skill_id}", { params: { path: { skill_id: id } } });
    if (error) alert(problemsOf(error).map((p) => p.message).join("\n")); else load();
  }
  const problems = saveProblems.length ? saveProblems : check.problems;

  return (
    <section>
      <h2>Skills</h2>
      <p className="meta">Step-by-step procedures an Agent loads when it needs them. Text only: no scripts or shell
        commands, and only <code>json</code> or <code>yaml</code> code blocks. Name Tools in backticks, e.g.
        <code>`query_declines`</code>; every Tool a Skill mentions must be one its Agents can use.</p>
      <table>
        <thead><tr><th>Name</th><th>Description</th><th>Tools mentioned</th><th>Attached to</th><th>v</th><th /></tr></thead>
        <tbody>{skills.map((s) => (
          <tr key={s.id}>
            <td>{s.name}</td><td>{s.description}</td>
            <td>{s.tools_mentioned.map((t) => <span key={t} className="badge">{t}</span>)}</td>
            <td>{s.attached_to.join(", ") || <span className="meta">none</span>}</td><td>{s.version}</td>
            <td><button onClick={() => edit(s)}>Edit</button>{" "}<button onClick={() => remove(s.id)}>Delete</button></td>
          </tr>))}
        </tbody>
      </table>

      <h3>{editing ? `Edit skill ${form.name}` : "New skill"}</h3>
      <form className="schedule-form" onSubmit={save}>
        <label>Name <input required value={form.name} disabled={!!editing} placeholder="decline-triage-procedure"
          pattern="[a-z0-9]+(-[a-z0-9]+)*" title="lowercase letters, digits and hyphens"
          onChange={(e) => set({ name: e.target.value })} /></label>
        <label className="wide">Description <input required value={form.description} style={{ flex: 1 }}
          placeholder="When the Agent should load this Skill" onChange={(e) => set({ description: e.target.value })} /></label>
        <label className="wide">Procedure (Markdown)
          <textarea rows={12} required value={form.body} onChange={(e) => set({ body: e.target.value })} /></label>
        <p className="wide">Tools mentioned: {check.tools_mentioned.length
          ? check.tools_mentioned.map((t) => <span key={t} className="badge">{t}</span>)
          : <span className="meta">none detected</span>}</p>
        {problems.length > 0 && <ul className="problems">{problems.map((p, i) => <li key={i}>{p.message}</li>)}</ul>}
        <button type="submit">{editing ? "Save new version" : "Create"}</button>
        {editing && <button type="button" onClick={reset}>Cancel</button>}
      </form>

      {editing && versions.length > 0 && (<>
        <h3>Versions</h3>
        <table>
          <thead><tr><th>v</th><th>Saved</th><th>Description</th><th>Tools mentioned</th></tr></thead>
          <tbody>{versions.map((v) => (
            <tr key={v.id}><td>{v.version}</td><td>{new Date(v.created_at).toLocaleString()}</td><td>{v.description}</td>
              <td>{v.tools_mentioned.join(", ")}</td></tr>))}
          </tbody>
        </table>
      </>)}
    </section>
  );
}
