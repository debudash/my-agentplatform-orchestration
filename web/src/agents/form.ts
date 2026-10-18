// The Agent editor's form state and how server errors map onto its fields.
import type { Schemas } from "../api/client";

export type AgentSpec = Schemas["AgentSpec"];
export type Contract = Schemas["OutputContract"];
export type ContractField = Schemas["ContractField"];
export type Limits = Schemas["Limits"];
export type ToolInfo = Schemas["ToolInfo"];
/** Messages by dotted field path, e.g. "limits.max_steps" or "tools.1" (pydantic `loc` without "body"). */
export type FieldErrors = Record<string, string[]>;

export const EMPTY_SPEC: AgentSpec = {
  name: "", role: "", system_prompt: "", model: "claude-haiku-5-5", effort: "medium", tools: [], denied_tools: [],
  output_contract: { name: "Generic", requires_evidence: false, fields: [] }, limits: {}, interaction_rules: [],
  runtime_profile: "standard", skills: [], channels: [], conversation_retention_hours: null,
  conversation_max_exchanges: null,
};

export const LIMIT_FIELDS: [keyof Limits, string, number, string][] = [
  ["max_tool_calls_per_step", "Tool calls per Step", 1, "count"],
  ["step_timeout_seconds", "Step timeout", 1, "seconds"],
  ["handoff_retries", "Handoff retries", 1, "0-5"],
  ["model_calls_per_minute", "Model calls per minute", 1, "count"],
  ["daily_cost_usd", "Daily cost budget", 0.01, "USD"],
  ["max_steps", "Max Steps per Run", 1, "count"],
  ["max_wall_seconds", "Run wall-clock", 1, "seconds"],
  ["max_cost_usd", "Run cost", 0.01, "USD"],
  ["max_tokens", "Run tokens", 1000, "tokens"],
];

/** Field errors from a failed save: FastAPI's `detail[].loc`, or the catalog's `problems[].element`. */
export function fieldErrors(body: unknown): { fields: FieldErrors; message: string } {
  const b = (body ?? {}) as { detail?: unknown; problems?: { element: string; message: string }[] };
  const fields: FieldErrors = {};
  const add = (path: string, msg: string) => { (fields[path || "agent"] ??= []).push(msg); };
  if (Array.isArray(b.detail)) {
    for (const d of b.detail as { loc: (string | number)[]; msg: string }[]) add(d.loc.slice(1).join("."), d.msg);
    return { fields, message: "Fix the highlighted fields." };
  }
  // Skill checks name their Skill ("skill:<name>"); file them under the Skills section by name.
  for (const p of b.problems ?? []) add(p.element.replace(/^skill:/, "skills."), p.message);
  return { fields, message: typeof b.detail === "string" ? b.detail : JSON.stringify(body) };
}

/** Messages for a field and everything under it. */
export function errorsAt(errors: FieldErrors, path: string): string[] {
  return Object.entries(errors).filter(([k]) => k === path || k.startsWith(`${path}.`)).flatMap(([, m]) => m);
}

/** Position-indexed errors of a list field ("tools.1") keyed by the item's value, so they follow the item. */
export function errorsByItem(errors: FieldErrors, path: string, items: string[]): Map<string, string[]> {
  const out = new Map<string, string[]>();
  items.forEach((item, i) => { const m = errorsAt(errors, `${path}.${i}`); if (m.length) out.set(item, m); });
  return out;
}

export function toggle(list: string[] | undefined, value: string, on: boolean): string[] {
  const rest = (list ?? []).filter((v) => v !== value);
  return on ? [...rest, value] : rest;
}

/** Interaction Rules only for allowlisted tools; a Side-effecting Tool is never autonomous (decision C3). */
export function cleanRules(spec: AgentSpec, tools: ToolInfo[]): Schemas["InteractionRule"][] {
  const sideEffecting = new Set(tools.filter((t) => t.side_effecting).map((t) => t.name));
  return (spec.interaction_rules ?? [])
    .filter((r) => (spec.tools ?? []).includes(r.tool))
    .map((r) => (sideEffecting.has(r.tool) ? { ...r, autonomous: false } : r));
}

export function numberOrNull(value: string): number | null {
  return value === "" ? null : Number(value);
}
