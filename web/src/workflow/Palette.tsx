// Agents and end nodes to drag onto the canvas (or click to add at a free spot).
import type { DragEvent } from "react";
import type { Schemas } from "../api/client";
import { DRAG_TYPE } from "./Canvas";
import type { EndStatus } from "./graph";

interface Props {
  agents: Schemas["AgentOut"][];
  onAddAgent: (name: string) => void;
  onAddEnd: (status: EndStatus) => void;
}

const ENDS: EndStatus[] = ["completed", "failed", "rejected"];

export default function Palette({ agents, onAddAgent, onAddEnd }: Props) {
  const drag = (payload: object) => (e: DragEvent) => {
    e.dataTransfer.setData(DRAG_TYPE, JSON.stringify(payload));
    e.dataTransfer.effectAllowed = "move";
  };
  return (
    <aside className="palette">
      <h4>Agents</h4>
      {agents.map((a) => (
        <button key={a.id} type="button" draggable onDragStart={drag({ agent: a.name })} onClick={() => onAddAgent(a.name)}
          title={`${a.spec.role || a.name} · ${a.spec.output_contract?.name}`}>
          {a.name} <span className="meta">{a.spec.output_contract?.name}</span>
        </button>))}
      <h4>End nodes</h4>
      {ENDS.map((s) => (
        <button key={s} type="button" draggable onDragStart={drag({ end: s })} onClick={() => onAddEnd(s)}
          className={`badge s-${s}`}>{s}</button>))}
      <p className="meta">Drag onto the canvas, then connect a node's right handle to another node's left handle.</p>
    </aside>
  );
}
