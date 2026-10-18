// Routing decisions the orchestrator made between Steps, from the `routed` and `loop_exhausted` events.
import { Schemas } from "../api/client";

type Ev = Schemas["EventOut"];
type Predicate = { field: string; op: string; value?: unknown };
type Condition = { mode?: "all" | "any"; predicates: Predicate[] };

// "verdict == reject", "confidence < 0.7 and affected_merchants not_empty"
export function describeCondition(c: Condition | null | undefined, isDefault?: boolean): string {
  if (!c) return isDefault ? "default" : "always";
  const parts = c.predicates.map((p) => `${p.field} ${p.op}${p.value === undefined || p.value === null ? "" : ` ${String(p.value)}`}`);
  return parts.join(c.mode === "any" ? " or " : " and ");
}

export function describeRoute(d: Record<string, any>): string {
  const label = d.label ? ` —${d.label}→ ` : " → ";
  return `${d.from}${label}${d.to}${d.max ? ` (loop ${d.loop}/${d.max})` : ""}`;
}

export default function RoutingDecisions({ events }: { events: Ev[] }) {
  const rows = events.filter((e) => e.type === "routed" || e.type === "loop_exhausted");
  if (!rows.length) return <p className="meta">No routing decisions yet.</p>;
  return (
    <ul className="routes">{rows.map((e) => {
      const d = e.data as Record<string, any>;
      return (
        <li key={e.id}>
          {e.type === "routed"
            ? <span>{describeRoute(d)} <span className="meta">because <code>{describeCondition(d.condition, d.default)}</code> (edge {d.edge})</span></span>
            : <span className="warn">loop limit {d.limit} reached on <code>{d.edge}</code> → {d.on_exhausted ?? "limit_exceeded"}</span>}
        </li>
      );
    })}</ul>
  );
}
