import { FormEvent, useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { api, Schemas } from "../api/client";

type Memory = Schemas["MemoryOut"];

function day(iso: string | null | undefined) {
  return iso ? new Date(iso).toLocaleString() : <span className="meta">never</span>;
}

async function sha256(text: string): Promise<string> {
  const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(text));
  return Array.from(new Uint8Array(digest), (b) => b.toString(16).padStart(2, "0")).join("");
}

function errText(err: unknown): string {
  const detail = (err as { detail?: unknown }).detail;
  return typeof detail === "string" ? detail : JSON.stringify(detail ?? err);
}

export default function MemoryPage() {
  const [agents, setAgents] = useState<Schemas["AgentOut"][]>([]);
  const [search] = useSearchParams();
  const [agentId, setAgentId] = useState(search.get("agent") ?? "");  // ?agent= from the Agent editor
  const [facts, setFacts] = useState<Memory[]>([]);
  const [pending, setPending] = useState<Memory[]>([]);
  const [fact, setFact] = useState("");
  const [expires, setExpires] = useState("");
  const [editing, setEditing] = useState<string | null>(null);
  const [error, setError] = useState("");

  const load = () => {
    api.GET("/memories", { params: { query: { status: "pending" } } }).then(({ data }) => setPending(data ?? []));
    if (agentId) {
      api.GET("/memories", { params: { query: { agent_id: agentId, scope: "agent" } } })
        .then(({ data }) => setFacts((data ?? []).filter((m) => m.status !== "pending")));
    } else setFacts([]);
  };
  useEffect(() => {
    api.GET("/agents").then(({ data }) => {
      setAgents(data ?? []);
      if (data?.length && !agentId) setAgentId(data[0].id);
    });
  }, []);
  useEffect(() => {
    load();
    const timer = setInterval(load, 5000);
    return () => clearInterval(timer);
  }, [agentId]);

  function reset() { setEditing(null); setFact(""); setExpires(""); setError(""); }
  function edit(m: Memory) {
    setEditing(m.id); setFact(m.fact); setError("");
    setExpires(m.expires_at ? new Date(m.expires_at).toISOString().slice(0, 16) : "");
  }
  async function save(e: FormEvent) {
    e.preventDefault();
    const expires_at = expires ? new Date(expires).toISOString() : null;
    const { error: err } = editing
      ? await api.PUT("/memories/{memory_id}", { params: { path: { memory_id: editing } }, body: { fact, expires_at } })
      : await api.POST("/memories", { body: { agent_id: agentId, fact, expires_at } });
    if (err) { setError(errText(err)); return; }
    reset(); load();
  }
  async function remove(id: string) {
    if (!confirm("Delete this fact?")) return;
    const { error: err } = await api.DELETE("/memories/{memory_id}", { params: { path: { memory_id: id } } });
    if (err) alert(errText(err)); else load();
  }
  async function decide(m: Memory, decision: "approve" | "reject") {
    const reason = decision === "reject" ? prompt("Reason for rejecting (optional)") ?? "" : "";
    // ISS-040: the decision is bound to the exact text shown here.
    const fact_hash = await sha256(m.fact);
    const { error: err } = await api.POST("/memories/{memory_id}/decision",
      { params: { path: { memory_id: m.id } }, body: { decision, reason, fact_hash } });
    if (err) alert(errText(err)); else load();
  }

  return (
    <section>
      <h2>Memory</h2>
      <p className="meta">Facts below reach the Agent's prompt as trusted. A fact an Agent proposes waits in the
        queue until a human approves it; expired facts are never used.</p>

      <h3>Pending memories ({pending.length})</h3>
      {pending.length === 0 ? <p className="meta">Nothing to review.</p> : (
        <table>
          <thead><tr><th>Agent</th><th>Proposed fact</th><th>Evidence</th><th>Source</th><th>Proposed</th><th /></tr></thead>
          <tbody>{pending.map((m) => {
            return (
              <tr key={m.id}>
                <td>{m.agent ?? "?"}</td>
                <td>{m.injection_suspected && <span className="error" title="Looks like a prompt injection">⚠ </span>}{m.fact}</td>
                <td>{m.evidence ?? <span className="meta">none</span>}</td>
                <td>{m.source}{m.run_id && <> · <Link to={`/runs/${m.run_id}`}>Run</Link></>}</td>
                <td>{day(m.created_at)}</td>
                <td>
                  <button onClick={() => decide(m, "approve")}>Approve</button>{" "}
                  <button onClick={() => decide(m, "reject")}>Reject</button>
                </td>
              </tr>);
          })}
          </tbody>
        </table>)}

      <h3>Agent facts</h3>
      <label>Agent{" "}
        <select value={agentId} onChange={(e) => { setAgentId(e.target.value); reset(); }}>
          {agents.map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}
        </select>
      </label>
      <table>
        <thead><tr><th>Fact</th><th>Status</th><th>Source</th><th>Added</th><th>Expires</th><th /></tr></thead>
        <tbody>{facts.map((m) => (
          <tr key={m.id} className={m.status === "rejected" ? "meta" : ""}>
            <td>{m.injection_suspected && <span className="error" title="Looks like a prompt injection">⚠ </span>}{m.fact}</td>
            <td>{m.status}{m.decided_by && <span className="meta"> by {m.decided_by}</span>}</td>
            <td>{m.source}{m.run_id && <> · <Link to={`/runs/${m.run_id}`}>Run</Link></>}</td>
            <td>{day(m.created_at)}</td>
            <td>{day(m.expires_at)}{m.expired && <span className="error"> expired, not used</span>}</td>
            <td>
              {m.status === "active" && <><button onClick={() => edit(m)}>Edit</button>{" "}</>}
              <button onClick={() => remove(m.id)}>Delete</button>
            </td>
          </tr>))}
        </tbody>
      </table>

      <h3>{editing ? "Edit fact" : "Add a fact"}</h3>
      <form className="schedule-form" onSubmit={save}>
        <label className="wide">Fact <textarea required rows={2} value={fact} onChange={(e) => setFact(e.target.value)} /></label>
        <label>Expires (optional) <input type="datetime-local" value={expires} onChange={(e) => setExpires(e.target.value)} /></label>
        <button type="submit" disabled={!agentId}>{editing ? "Save" : "Add"}</button>
        {editing && <button type="button" onClick={reset}>Cancel</button>}
        {error && <p className="error">{error}</p>}
      </form>
    </section>
  );
}
