// S11: files the Run's sandboxed Agents staged, and whether an approved release_artifact copied them out.
import { useEffect, useState } from "react";
import { api, Schemas } from "../api/client";

export default function RunArtifacts({ runId, version }: { runId: string; version: number }) {
  const [artifacts, setArtifacts] = useState<Schemas["ArtifactOut"][]>([]);
  useEffect(() => {
    api.GET("/runs/{run_id}/artifacts", { params: { path: { run_id: runId } } }).then(({ data }) => setArtifacts(data ?? []));
  }, [runId, version]);
  if (!artifacts.length) return null;
  return (
    <>
      <h3>Artifacts <small>(model-written files staged in the sandbox; released only after an Approval)</small></h3>
      <table>
        <thead><tr><th>Name</th><th>Size</th><th>sha256</th><th>Status</th><th>Released to</th></tr></thead>
        <tbody>{artifacts.map((a) => (
          <tr key={a.id}>
            <td><code>{a.name}</code></td><td>{a.size} B</td><td><code>{a.sha256.slice(0, 16)}</code></td>
            <td><span className={`badge s-${a.status === "released" ? "completed" : "pending"}`}>{a.status}</span></td>
            <td>{a.released_path ? <code>{a.released_path}</code> : <span className="meta">—</span>}</td>
          </tr>))}
        </tbody>
      </table>
    </>
  );
}
