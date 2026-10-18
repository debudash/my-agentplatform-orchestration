// The conversation between Agents: each Handoff with its contract, key fields and cited evidence.
import { Schemas } from "../api/client";
import EvidenceChip from "./EvidenceChip";

type Handoff = Schemas["HandoffOut"];
const HEADLINE = ["verdict", "classification", "summary", "feedback", "result", "reply"];

export default function HandoffTrail({ handoffs, latestCall, onSelect }: {
  handoffs: Handoff[]; latestCall: Record<string, string>; onSelect: (callId: string) => void;
}) {
  if (!handoffs.length) return <p className="meta">No Handoffs yet.</p>;
  return (
    <ol className="trail">
      {handoffs.map((h) => {
        const p = h.payload as Record<string, unknown>;
        const cited = Array.isArray(p.evidence_ids) ? (p.evidence_ids as string[]) : [];
        const rest = Object.entries(p).filter(([k]) => !HEADLINE.includes(k) && k !== "rationale" && k !== "evidence_ids");
        return (
          <li key={h.id} className="handoff">
            <div className="handoff-head"><b>{h.agent}</b> <span className="badge">{h.contract}</span>
              <small className="meta"> node {h.node_id} · {new Date(h.created_at).toLocaleTimeString()}</small></div>
            {HEADLINE.filter((k) => p[k] !== undefined && p[k] !== null).map((k) => (
              <p key={k}><span className="field">{k}</span> {k === "verdict" || k === "classification"
                ? <span className={`badge v-${String(p[k])}`}>{String(p[k])}</span> : String(p[k])}</p>))}
            {p.rationale !== undefined && <p><span className="field">rationale</span> <i>{String(p.rationale)}</i></p>}
            {rest.length > 0 && <p className="meta">{rest.map(([k, v]) => `${k}: ${JSON.stringify(v)}`).join(" · ")}</p>}
            <p><span className="field">evidence</span> {cited.length
              ? cited.map((id) => <EvidenceChip key={id} id={id} callId={latestCall[id]} onSelect={onSelect} />)
              : <span className="meta">none cited</span>}</p>
          </li>
        );
      })}
    </ol>
  );
}
