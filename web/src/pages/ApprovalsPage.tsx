import { useEffect, useState } from "react";
import { api, Schemas } from "../api/client";
import ApprovalCard, { useMe } from "../components/ApprovalCard";

type Status = "pending" | "all";

export default function ApprovalsPage() {
  const me = useMe();
  const [status, setStatus] = useState<Status>("pending");
  const [actions, setActions] = useState<Schemas["ProposedActionOut"][]>([]);
  const load = () => api.GET("/proposed-actions", { params: { query: { status } } }).then(({ data }) => setActions(data ?? []));
  useEffect(() => {
    load();
    const timer = setInterval(load, 4000);
    return () => clearInterval(timer);
  }, [status]);
  return (
    <section>
      <h2>Approvals</h2>
      <p className="meta">Agents only propose side effects. An approver who did not start the Run decides; the platform then
        carries out exactly the approved arguments once. You are <b>{me?.user}</b> ({me?.roles.join(", ")}).{" "}
        <label>show <select value={status} onChange={(e) => setStatus(e.target.value as Status)}>
          <option value="pending">pending</option><option value="all">all</option></select></label>
      </p>
      {actions.length === 0 && <p>Nothing {status === "pending" ? "waiting for a decision" : "yet"}.</p>}
      {actions.map((a) => <ApprovalCard key={a.id} action={a} onDecided={load} />)}
    </section>
  );
}
