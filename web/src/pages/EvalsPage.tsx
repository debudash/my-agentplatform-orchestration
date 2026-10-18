import { useEffect, useState } from "react";
import { api, Schemas } from "../api/client";

const pct = (v: number | null | undefined) => (v == null ? "—" : `${Math.round(v * 100)}%`);
const usd = (v: number | null | undefined) => (v == null ? "—" : `$${v.toFixed(4)}`);

// S13 (story 96): stored eval runs (model results only; scripted smoke runs are never stored) and one run's
// per-case, per-evaluator table.
export default function EvalsPage() {
  const [runs, setRuns] = useState<Schemas["EvalRunSummaryOut"][]>([]);
  const [open, setOpen] = useState<Schemas["EvalRunOut"] | null>(null);
  useEffect(() => { api.GET("/evals").then(({ data }) => setRuns(data ?? [])); }, []);
  const show = (id: string) =>
    api.GET("/evals/{eval_run_id}", { params: { path: { eval_run_id: id } } }).then(({ data }) => setOpen(data ?? null));
  const names = open ? Object.keys(open.evaluators) : [];
  return (
    <section>
      <h2>Evals</h2>
      {runs.length === 0 && <p>No eval results stored yet. <code>make eval-record</code> records them with a key;
        <code> make eval</code> replays them offline.</p>}
      <table>
        <thead><tr><th>When</th><th>Label</th><th>Split</th><th>Mode</th><th>Dataset</th><th>Prompts / model</th>
          <th>Deterministic</th><th>End-to-end</th><th>Test det. / e2e</th><th>Rubric</th><th>Cost per task</th></tr></thead>
        <tbody>{runs.map((r) => (
          <tr key={r.id}>
            <td><a href="#" onClick={(e) => { e.preventDefault(); show(r.id); }}>{new Date(r.created_at).toLocaleString()}</a></td>
            <td>{r.label}</td><td>{r.split}</td><td><span className="badge">{r.mode}</span></td>
            <td><code>{r.dataset_version ?? "—"}</code></td>
            <td>{r.prompts ?? "v1"} · {r.model_override ?? r.models.join(", ")}</td>
            <td>{pct(r.deterministic_pass_rate)}</td><td>{pct(r.e2e_success)}</td>
            <td>{pct(r.test_deterministic_pass_rate)} / {pct(r.test_e2e_success)}</td>
            <td>{r.rubric_mean ?? "—"}</td><td>{usd(r.cost_per_completed_task_usd)}</td>
          </tr>))}
        </tbody>
      </table>
      {open && (
        <>
          <h3>{open.label} · {open.cases} cases · judge agreement {pct(open.judge_agreement_exact)} exact,
            {" "}{pct(open.judge_agreement_within_one)} within one · cassette misses {open.cassette_misses}</h3>
          <table>
            <thead><tr><th>Case</th><th>Split</th><th>Category</th><th>Status</th>
              {names.map((n) => <th key={n}>{n}</th>)}<th>Judge</th><th>Cost</th></tr></thead>
            <tbody>{open.results.map((c) => (
              <tr key={c.id}>
                <td>{c.id}</td><td>{c.split}</td><td>{c.category}</td>
                <td><span className={`badge s-${c.status}`}>{c.status}</span></td>
                {names.map((n) => {
                  const e = c.evaluators.find((x) => x.name === n);
                  return <td key={n} title={e?.details}>
                    <span className={`badge ${e?.passed ? "s-completed" : "s-failed"}`}>{e ? (e.passed ? "pass" : "fail") : "—"}</span></td>;
                })}
                <td title={c.judge_error ?? ""}>{Object.entries(c.judge_scores).map(([k, v]) => `${k}: ${v}`).join(", ") || "—"}</td>
                <td>{usd(c.cost_usd)}</td>
              </tr>))}
            </tbody>
          </table>
        </>
      )}
    </section>
  );
}
