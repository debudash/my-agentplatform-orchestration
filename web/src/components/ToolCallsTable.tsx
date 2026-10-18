// Every tool call in the Run: what was asked, what came back, and the evidence ID it produced.
import { Fragment, useState } from "react";
import { Schemas } from "../api/client";
import { callAnchor } from "./EvidenceChip";

type ToolCall = Schemas["ToolCallOut"];
type Untrusted = { source: string; text: string; injection_suspected?: boolean };

export default function ToolCallsTable({ calls, stepSeq, selected }: {
  calls: ToolCall[]; stepSeq: Record<string, number>; selected: string | null;
}) {
  const [open, setOpen] = useState<Set<string>>(new Set());
  const toggle = (id: string) => setOpen((prev) => {
    const next = new Set(prev);
    if (next.has(id)) next.delete(id); else next.add(id);
    return next;
  });
  if (!calls.length) return <p className="meta">No tool calls yet.</p>;
  return (
    <table className="calls">
      <thead><tr><th>Step</th><th>Tool</th><th>Args</th><th>Result</th><th>Evidence</th><th>ms</th><th>Attempts</th><th /></tr></thead>
      <tbody>{calls.map((c) => {
        const untrusted = (c.result.untrusted_text ?? []) as Untrusted[];
        const isOpen = open.has(c.id) || selected === c.id;
        return (
          <Fragment key={c.id}>
            <tr id={callAnchor(c.id)}
              className={selected === c.id ? "selected" : ""}>
              <td>{stepSeq[c.step_id] ?? "?"}</td>
              <td><code>{c.tool}</code>{c.injection_suspected && <span className="warn" title="Injection suspected in untrusted text"> ⚠</span>}</td>
              <td><code className="args">{JSON.stringify(c.args)}</code></td>
              <td>{c.ok ? <span className="badge s-completed">ok</span> : <span className="badge s-failed">{c.error_code}</span>}</td>
              <td>{c.evidence_id ? <code>{c.evidence_id}</code> : ""}</td>
              <td>{c.duration_ms}</td><td>{c.attempts}</td>
              <td><button type="button" onClick={() => toggle(c.id)}>{isOpen ? "hide" : "result"}</button></td>
            </tr>
            {isOpen && (
              <tr className="detail"><td colSpan={8}>
                <pre>{JSON.stringify(c.result.data ?? c.result.error ?? {}, null, 1)}</pre>
                {untrusted.map((u, i) => (
                  <div key={i} className={`untrusted ${u.injection_suspected ? "suspect" : ""}`}>
                    <small>untrusted · {u.source}{u.injection_suspected ? " · ⚠ injection suspected" : ""}</small>
                    <pre>{u.text}</pre>
                  </div>))}
              </td></tr>)}
          </Fragment>
        );
      })}</tbody>
    </table>
  );
}
