// Version history of an Agent and the version each recent Run pinned.
import { Link } from "react-router-dom";
import type { Schemas } from "../api/client";

interface Props { name: string; versions: Schemas["AgentVersionOut"][]; runs: Schemas["RunSummary"][] }

export default function HistoryPanel({ name, versions, runs }: Props) {
  const versionOf = new Map(versions.map((v) => [v.id, v.version]));
  return (
    <aside className="agent-side">
      <div className="panel">
        <h4>Versions</h4>
        <p className="meta">Every save is a new version; a Run keeps the version it started with.</p>
        <ul className="versions">{versions.map((v) => (
          <li key={v.id}>v{v.version} · {v.created_by} · {new Date(v.created_at).toLocaleString()}
            <span className="meta"> · {v.spec.model} · {(v.spec.tools ?? []).length} tools</span></li>))}
        </ul>
      </div>
      <div className="panel">
        <h4>Recent Runs</h4>
        {runs.length === 0 ? <p className="meta">No Runs yet.</p> : (
          <table className="recent-runs">
            <thead><tr><th>Run</th><th>Status</th><th>Used</th><th>When</th></tr></thead>
            <tbody>{runs.map((r) => {
              const pinned = versionOf.get(String(r.agent_versions?.[name] ?? ""));
              return (
                <tr key={r.id}>
                  <td><Link to={`/runs/${r.id}`}>{r.workflow}</Link></td>
                  <td><span className={`badge s-${r.status}`}>{r.status}</span></td>
                  <td>{pinned ? `v${pinned}` : "?"}</td>
                  <td className="meta">{new Date(r.created_at).toLocaleString()}</td>
                </tr>);
            })}</tbody>
          </table>
        )}
      </div>
    </aside>
  );
}
