// An evidence ID cited by a Handoff. Clicking it highlights and scrolls to the latest tool call that produced it.
export function callAnchor(callId: string): string {
  return `call-${callId}`;
}

export default function EvidenceChip({ id, callId, onSelect }: { id: string; callId?: string; onSelect: (callId: string) => void }) {
  const select = () => {
    if (!callId) return;
    onSelect(callId);
    document.getElementById(callAnchor(callId))?.scrollIntoView({ behavior: "smooth", block: "center" });
  };
  return (
    <button type="button" className={`chip ${callId ? "" : "chip-unknown"}`} onClick={select}
      title={callId ? "Show the tool call behind this evidence" : "No successful tool call in this Run produced this ID"}>
      {id}
    </button>
  );
}
