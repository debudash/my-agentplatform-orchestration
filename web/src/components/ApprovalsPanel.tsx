import { useEffect, useState } from "react";
import { api, Schemas } from "../api/client";
import ApprovalCard from "./ApprovalCard";

// The Run's Proposed Actions, with Approve/Reject while it awaits approval. `version` reloads it on Run events.
export default function ApprovalsPanel({ runId, version }: { runId: string; version: number }) {
  const [actions, setActions] = useState<Schemas["ProposedActionOut"][]>([]);
  const load = () => api.GET("/proposed-actions", { params: { query: { run_id: runId, status: "all" } } })
    .then(({ data }) => setActions(data ?? []));
  useEffect(() => { load(); }, [runId, version]);
  if (actions.length === 0) return null;
  return (
    <>
      <h3>Proposed Actions</h3>
      {actions.map((a) => <ApprovalCard key={a.id} action={a} onDecided={load} />)}
    </>
  );
}
