// The canvas: draws a WorkflowSpec with @xyflow/react and turns drags, connections and deletes into spec edits.
import { DragEvent, useMemo, useState } from "react";
import {
  applyNodeChanges, Background, Connection, Controls, Edge, EdgeChange, MarkerType, Node, NodeChange, Position,
  ReactFlow, useReactFlow,
} from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import type { Schemas } from "../api/client";
import { describeCondition } from "./conditions";
import { addAgentNode, addEndNode, connect, EndStatus, removeEdges, removeNodes, WorkflowSpec } from "./graph";
import { nodeTitle } from "./Panels";

export type Selection = { kind: "node" | "edge"; id: string } | null;
export const DRAG_TYPE = "application/x-yuno-node"; // payload: {"agent": name} or {"end": status}

interface Props {
  spec: WorkflowSpec;
  agents: Map<string, Schemas["AgentOut"]>;
  problems: Map<string, string[]>;
  selection: Selection;
  onSelect: (s: Selection) => void;
  onChange: (update: (spec: WorkflowSpec) => WorkflowSpec) => void;
}

const ERROR = "#d92d20";

function edgeLabel(e: Schemas["Edge"]): string {
  const what = e.is_default ? "else" : e.condition ? describeCondition(e.condition) : "always";
  const loop = e.max_traversals != null ? ` · ≤${e.max_traversals}×` : "";
  return `${e.order}. ${e.label || what}${loop}`;
}

export default function Canvas({ spec, agents, problems, selection, onSelect, onChange }: Props) {
  const flow = useReactFlow();
  // View-only state xyflow measures (size, dragging); positions live in the spec.
  const [view, setView] = useState<Record<string, Partial<Node>>>({});

  const nodes: Node[] = useMemo(() => spec.nodes.map((n) => {
    const errors = problems.get(`node:${n.id}`);
    const contract = agents.get(n.agent ?? "")?.spec.output_contract?.name;
    return {
      ...view[n.id], id: n.id, position: { x: n.position?.x ?? 0, y: n.position?.y ?? 0 },
      type: n.kind === "end" ? "output" : "default", sourcePosition: Position.Right, targetPosition: Position.Left,
      selected: selection?.kind === "node" && selection.id === n.id,
      className: `wf-node wf-${n.kind === "end" ? `end-${n.end_status}` : "agent"}${errors ? " has-problem" : ""}`,
      data: {
        label: (
          <div title={errors?.join("\n")}>
            {spec.start === n.id && <span className="badge s-active">start</span>} <strong>{nodeTitle(n)}</strong>
            {n.kind === "agent" && <div className="meta">{contract ?? "unknown Agent"}</div>}
            {errors && <div className="node-error">⚠ {errors[0]}</div>}
          </div>
        ),
      },
    };
  }), [spec, agents, problems, selection, view]);

  const edges: Edge[] = useMemo(() => (spec.edges ?? []).map((e) => {
    const errors = problems.get(`edge:${e.id}`);
    return {
      id: e.id, source: e.source, target: e.target, selected: selection?.kind === "edge" && selection.id === e.id,
      label: `${errors ? "⚠ " : ""}${edgeLabel(e)}`, markerEnd: { type: MarkerType.ArrowClosed },
      animated: e.max_traversals != null,
      style: errors ? { stroke: ERROR, strokeWidth: 2 } : e.is_default ? { strokeDasharray: "6 4" } : undefined,
      labelStyle: errors ? { fill: ERROR } : undefined,
    };
  }), [spec, problems, selection]);

  function onNodesChange(changes: NodeChange[]) {
    const next = applyNodeChanges(changes.filter((c) => c.type !== "remove" && c.type !== "select"), nodes);
    setView(Object.fromEntries(next.map((n) => [n.id, { measured: n.measured, dragging: n.dragging }])));
    const moved = new Map(changes.flatMap((c) => (c.type === "position" && c.position ? [[c.id, c.position]] : [])));
    const removed = changes.flatMap((c) => (c.type === "remove" ? [c.id] : []));
    if (moved.size || removed.length) {
      onChange((s) => removeNodes({ ...s, nodes: s.nodes.map((n) => (moved.has(n.id) ? { ...n, position: moved.get(n.id)! } : n)) }, removed));
    }
    if (removed.length) onSelect(null);
  }

  function onEdgesChange(changes: EdgeChange[]) {
    const removed = changes.flatMap((c) => (c.type === "remove" ? [c.id] : []));
    if (removed.length) { onChange((s) => removeEdges(s, removed)); onSelect(null); }
  }

  function onConnect(c: Connection) {
    if (c.source && c.target) onChange((s) => connect(s, c.source, c.target));
  }

  function onDrop(event: DragEvent) {
    event.preventDefault();
    const raw = event.dataTransfer.getData(DRAG_TYPE);
    if (!raw) return;
    const item = JSON.parse(raw) as { agent?: string; end?: EndStatus };
    const position = flow.screenToFlowPosition({ x: event.clientX, y: event.clientY });
    onChange((s) => (item.agent ? addAgentNode(s, item.agent, position) : addEndNode(s, item.end ?? "completed", position)));
  }

  return (
    <div className="canvas" onDrop={onDrop} onDragOver={(e) => { e.preventDefault(); e.dataTransfer.dropEffect = "move"; }}>
      <ReactFlow nodes={nodes} edges={edges} onNodesChange={onNodesChange} onEdgesChange={onEdgesChange}
        onConnect={onConnect} onNodeClick={(_, n) => onSelect({ kind: "node", id: n.id })}
        onEdgeClick={(_, e) => onSelect({ kind: "edge", id: e.id })} onPaneClick={() => onSelect(null)}
        fitView deleteKeyCode={["Delete", "Backspace"]}>
        <Background /><Controls />
      </ReactFlow>
    </div>
  );
}
