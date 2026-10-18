import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api, Schemas } from "../api/client";

type Action = Schemas["ProposedActionOut"];
type Me = Schemas["Principal"];

let mePromise: Promise<Me | undefined> | null = null;
export function useMe(): Me | undefined {
  const [me, setMe] = useState<Me | undefined>();
  useEffect(() => {
    mePromise ??= api.GET("/me").then(({ data }) => data);
    mePromise.then(setMe);
  }, []);
  return me;
}

// Why the current user may not decide, or "" if they may. The API enforces the same rules (S7).
export function blockedReason(me: Me | undefined, a: Action): string {
  if (!me) return "loading identity…";
  if (!me.roles.includes("approver")) return `${me.user} is not an approver; switch to ben or admin to decide.`;
  if (a.run_triggered_by === me.user) return `${me.user} started this Run; separation of duties means another approver decides.`;
  return "";
}

/** S11: what a release would copy out of the sandbox. Model-written code: shown as text, never run. */
function ArtifactPreview({ id }: { id: string }) {
  const [artifact, setArtifact] = useState<Schemas["ArtifactOut"]>();
  useEffect(() => {
    api.GET("/artifacts/{artifact_id}", { params: { path: { artifact_id: id } } }).then(({ data }) => setArtifact(data));
  }, [id]);
  if (!artifact) return null;
  return (
    <details className="artifact">
      <summary>{artifact.name} · {artifact.size} bytes · sha256 <code>{artifact.sha256.slice(0, 12)}</code> ·{" "}
        {artifact.status} (model-written code; review before approving)</summary>
      <pre>{artifact.content}</pre>
    </details>
  );
}

export default function ApprovalCard({ action, onDecided }: { action: Action; onDecided?: () => void }) {
  const me = useMe();
  const [reason, setReason] = useState("");
  const [error, setError] = useState("");
  const blocked = blockedReason(me, action);
  const decide = async (decision: "approve" | "reject") => {
    setError("");
    const { error: err } = await api.POST("/proposed-actions/{action_id}/decision", {
      params: { path: { action_id: action.id } }, body: { decision, reason, args_hash: action.args_hash } });
    if (err) setError(String((err as { detail?: unknown }).detail ?? "decision refused"));
    else onDecided?.();
  };
  const args = action.args as Record<string, unknown>;
  return (
    <div className="approval">
      <div className="approval-head">
        <b>{action.tool}</b> <span className={`badge s-${action.status}`}>{action.status}</span>{" "}
        {action.kind === "tool_call" && <span className="badge s-running"
          title="An Interaction Rule says this tool needs a human; the Agent is waiting inside its Step">
          tool call — agent is waiting</span>}{" "}
        <span className="meta">
          <Link to={`/runs/${action.run_id}`}>{action.workflow}</Link> · {action.agent} · started by {action.run_triggered_by}
          {" "}· expires {new Date(action.expires_at).toLocaleString()}
        </span>
      </div>
      <table className="args"><tbody>
        {Object.entries(args).map(([k, v]) => <tr key={k}><th>{k}</th><td>{String(v)}</td></tr>)}
      </tbody></table>
      {action.tool === "release_artifact" && typeof args.artifact_id === "string" &&
        <ArtifactPreview id={args.artifact_id} />}
      <p className="meta">evidence:{" "}
        {action.evidence.map((e) => (
          <Link key={e.evidence_id} className="chip" to={`/runs/${action.run_id}#${e.tool_call_id ?? ""}`}
            title={e.tool ?? "not found in this Run"}>{e.evidence_id}{e.tool ? ` · ${e.tool}` : ""}</Link>))}
        {" "}· hash <code>{action.args_hash.slice(0, 12)}</code>
      </p>
      {action.approval && (
        <p className="meta">{action.approval.decision} by <b>{action.approval.decided_by}</b> at{" "}
          {new Date(action.approval.created_at).toLocaleString()}{action.approval.reason ? ` — “${action.approval.reason}”` : ""}</p>)}
      {action.status === "pending" && (blocked
        ? <p className="notice">{blocked}</p>
        : <div className="decide">
            <input placeholder={action.kind === "tool_call" ? "reason (sent to the waiting Agent on reject)" : "reason (sent back to the Workflow on reject)"} value={reason}
              onChange={(e) => setReason(e.target.value)} />
            <button onClick={() => decide("approve")}>Approve</button>
            <button onClick={() => decide("reject")}>Reject</button>
          </div>)}
      {error && <p className="error">{error}</p>}
    </div>
  );
}
