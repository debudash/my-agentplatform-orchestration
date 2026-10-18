// Condition-builder logic, kept free of React: which fields an edge can test, and how predicate rows become
// the structured Condition the server interprets. Which operators fit which field type is the server's rule,
// read from GET /contracts (`operators_by_type`); nothing here repeats it.
import type { Schemas } from "../api/client";

export type Op = Schemas["Op"];
export type Condition = Schemas["Condition"];
export type OutputContract = Schemas["OutputContract"];
export type FieldKind = Schemas["FieldType"];
export type OperatorTable = Schemas["ContractsOut"]["operators_by_type"];

export interface FieldOption {
  path: string; // "confidence", "affected_merchants.length", "evidence_ids"
  kind: FieldKind; // `<list>.length` is a number
  enumValues: string[];
  description: string;
}

export interface Row { field: string; op: Op; value: unknown }

/** Operators that take no value (UX only: they hide the value input). */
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

export function operatorsFor(kind: FieldKind | undefined, table: OperatorTable): Op[] {
  return (kind && table[kind]) || [];
}

export function defaultValue(option: FieldOption | undefined, op: Op): unknown {
  if (NO_VALUE_OPS.includes(op) || !option) return null;
  const one = option.kind === "number" ? 0 : option.kind === "boolean" ? true
    : option.kind === "enum" ? option.enumValues[0] : "";
  return op === "in" ? [one] : one;
}

/** A fresh row on the first field. */
export function newRow(options: FieldOption[], table: OperatorTable): Row {
  const first = options[0];
  const op = operatorsFor(first?.kind, table)[0];
  return { field: first?.path ?? "", op, value: defaultValue(first, op) };
}

/** Apply a change to a row, keeping its operator and value valid for the (possibly new) field. */
export function updateRow(row: Row, patch: Partial<Row>, options: FieldOption[], table: OperatorTable): Row {
  const next = { ...row, ...patch };
  const option = options.find((o) => o.path === next.field);
  const ops = operatorsFor(option?.kind, table);
  if (ops.length && !ops.includes(next.op)) next.op = ops[0];
  const fieldChanged = patch.field !== undefined && patch.field !== row.field;
  if (patch.value === undefined && (fieldChanged || !sameShape(row.op, next.op))) next.value = defaultValue(option, next.op);
  return next;
}

function sameShape(a: Op, b: Op): boolean {
  const shape = (op: Op) => (NO_VALUE_OPS.includes(op) ? "none" : op === "in" ? "list" : "one");
  return shape(a) === shape(b);
}

/** Text typed for an `in` list ("0.1, 0.2") as the values the server expects. */
export function parseList(text: string, kind: FieldKind | undefined): unknown[] {
  const parts = text.split(",").map((t) => t.trim()).filter(Boolean);
  return kind === "number" ? parts.map(Number) : parts;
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
