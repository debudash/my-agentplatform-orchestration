// Condition-builder logic, kept free of React: which fields an edge can test, which operators fit
// each field type, and how predicate rows become the structured Condition the server interprets.
import type { Schemas } from "../api/client";

export type Op = Schemas["Op"];
export type Condition = Schemas["Condition"];
export type OutputContract = Schemas["OutputContract"];
export type FieldKind = "text" | "number" | "boolean" | "enum" | "list";

export interface FieldOption {
  path: string; // "confidence", "affected_merchants.length", "evidence_ids"
  kind: FieldKind; // `<list>.length` is a number
  enumValues: string[];
  description: string;
}

export interface Row { field: string; op: Op; value: unknown }

const OPS: Record<FieldKind, Op[]> = {
  number: ["<", "<=", ">", ">=", "==", "!="],
  enum: ["==", "!=", "in"],
  text: ["==", "!=", "is_empty", "not_empty"],
  boolean: ["=="],
  list: ["is_empty", "not_empty"],
};
export const NO_VALUE_OPS: Op[] = ["is_empty", "not_empty"];

/** The fields an edge leaving an Agent can test: its Output Contract, plus evidence_ids and list lengths. */
export function fieldOptions(contract: OutputContract | undefined): FieldOption[] {
  const out: FieldOption[] = [];
  const list = (name: string, description: string) => {
    out.push({ path: name, kind: "list", enumValues: [], description });
    out.push({ path: `${name}.length`, kind: "number", enumValues: [], description: `number of ${name}` });
  };
  for (const f of contract?.fields ?? []) {
    if (f.type === "list") list(f.name, f.description);
    else out.push({ path: f.name, kind: f.type, enumValues: f.enum_values ?? [], description: f.description });
  }
  list("evidence_ids", "evidence IDs cited");
  return out;
}

export function operatorsFor(kind: FieldKind | undefined): Op[] {
  return kind ? OPS[kind] : ["==", "!="];
}

export function defaultValue(option: FieldOption | undefined, op: Op): unknown {
  if (NO_VALUE_OPS.includes(op) || !option) return null;
  switch (option.kind) {
    case "number": return 0;
    case "boolean": return true;
    case "enum": return op === "in" ? [option.enumValues[0]] : option.enumValues[0];
    default: return "";
  }
}

/** A fresh row on the first field. */
export function newRow(options: FieldOption[]): Row {
  const first = options[0];
  const op = operatorsFor(first?.kind)[0];
  return { field: first?.path ?? "", op, value: defaultValue(first, op) };
}

/** Apply a change to a row, keeping its operator and value valid for the (possibly new) field. */
export function updateRow(row: Row, patch: Partial<Row>, options: FieldOption[]): Row {
  const next = { ...row, ...patch };
  const option = options.find((o) => o.path === next.field);
  const ops = operatorsFor(option?.kind);
  if (!ops.includes(next.op)) next.op = ops[0];
  const fieldChanged = patch.field !== undefined && patch.field !== row.field;
  if (patch.value === undefined && (fieldChanged || !sameShape(row.op, next.op))) next.value = defaultValue(option, next.op);
  return next;
}

function sameShape(a: Op, b: Op): boolean {
  const shape = (op: Op) => (NO_VALUE_OPS.includes(op) ? "none" : op === "in" ? "list" : "one");
  return shape(a) === shape(b);
}

export function rowsFrom(condition: Condition | null | undefined): Row[] {
  return (condition?.predicates ?? []).map((p) => ({ field: p.field, op: p.op, value: p.value ?? null }));
}

/** The structured Condition the server stores; null when there are no rows (the edge always matches). */
export function buildCondition(mode: Condition["mode"], rows: Row[]): Condition | null {
  if (rows.length === 0) return null;
  return { mode, predicates: rows.map((r) => ({ field: r.field, op: r.op, value: NO_VALUE_OPS.includes(r.op) ? null : r.value })) };
}

export function describeCondition(condition: Condition | null | undefined): string {
  if (!condition) return "";
  const parts = condition.predicates.map((p) =>
    NO_VALUE_OPS.includes(p.op) ? `${p.field} ${p.op.replace("_", " ")}` : `${p.field} ${p.op} ${JSON.stringify(p.value)}`);
  return parts.join(condition.mode === "all" ? " and " : " or ");
}
