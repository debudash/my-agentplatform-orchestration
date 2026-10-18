// all/any + predicate rows. Fields come from the source Agent's Output Contract; operators from the server's table.
import { useState } from "react";
import {
  buildCondition, Condition, FieldOption, NO_VALUE_OPS, newRow, OperatorTable, operatorsFor, parseList, Row, rowsFrom,
  updateRow,
} from "./conditions";

interface Props {
  condition: Condition | null | undefined;
  options: FieldOption[];
  operators: OperatorTable;
  onChange: (condition: Condition | null) => void;
}

export default function ConditionBuilder({ condition, options, operators, onChange }: Props) {
  const mode = condition?.mode ?? "all";
  const rows = rowsFrom(condition);
  const emit = (next: Row[], nextMode = mode) => onChange(buildCondition(nextMode, next));
  const change = (i: number, patch: Partial<Row>) =>
    emit(rows.map((r, j) => (j === i ? updateRow(r, patch, options, operators) : r)));

  return (
    <div className="condition">
      {rows.length > 1 && (
        <label>Match
          <select value={mode} onChange={(e) => emit(rows, e.target.value as Condition["mode"])}>
            <option value="all">all of</option><option value="any">any of</option>
          </select>
        </label>
      )}
      {rows.map((row, i) => {
        const option = options.find((o) => o.path === row.field);
        const ops = operatorsFor(option?.kind, operators);
        return (
          <div className="predicate" key={i}>
            <select aria-label="field" value={row.field} onChange={(e) => change(i, { field: e.target.value })}>
              {!option && <option value={row.field}>{row.field || "choose…"} (not in contract)</option>}
              {options.map((o) => <option key={o.path} value={o.path} title={o.description}>{o.path} · {o.kind}</option>)}
            </select>
            <select aria-label="operator" value={row.op} onChange={(e) => change(i, { op: e.target.value as Row["op"] })}>
              {!ops.includes(row.op) && <option value={row.op}>{row.op}</option>}
              {ops.map((op) => <option key={op} value={op}>{op.replace("_", " ")}</option>)}
            </select>
            <ValueInput row={row} option={option} onChange={(value) => change(i, { value })} />
            <button type="button" title="remove" onClick={() => emit(rows.filter((_, j) => j !== i))}>×</button>
          </div>
        );
      })}
      <button type="button" disabled={!options.length} onClick={() => emit([...rows, newRow(options, operators)])}>
        + condition</button>
      {rows.length === 0 && <p className="meta">No condition: this edge always matches when it is checked.</p>}
    </div>
  );
}

function ValueInput({ row, option, onChange }: { row: Row; option?: FieldOption; onChange: (v: unknown) => void }) {
  if (NO_VALUE_OPS.includes(row.op)) return null;
  if (option?.kind === "enum") {
    if (row.op === "in") {
      const chosen = Array.isArray(row.value) ? (row.value as string[]) : [];
      return (
        <span className="enum-set">{option.enumValues.map((v) => (
          <label key={v}><input type="checkbox" checked={chosen.includes(v)}
            onChange={(e) => onChange(e.target.checked ? [...chosen, v] : chosen.filter((c) => c !== v))} />{v}</label>))}
        </span>
      );
    }
    return (
      <select aria-label="value" value={String(row.value ?? "")} onChange={(e) => onChange(e.target.value)}>
        {!option.enumValues.includes(String(row.value)) && <option value={String(row.value ?? "")}>{String(row.value)} (not allowed)</option>}
        {option.enumValues.map((v) => <option key={v} value={v}>{v}</option>)}
      </select>
    );
  }
  if (row.op === "in") {
    return <ListInput key={row.field} value={row.value} onChange={(text) => onChange(parseList(text, option?.kind))} />;
  }
  switch (option?.kind) {
    case "number":
      return <input aria-label="value" type="number" step="any" value={typeof row.value === "number" ? row.value : ""}
        onChange={(e) => onChange(e.target.value === "" ? null : Number(e.target.value))} />;
    case "boolean":
      return (
        <select aria-label="value" value={String(row.value)} onChange={(e) => onChange(e.target.value === "true")}>
          <option value="true">true</option><option value="false">false</option>
        </select>
      );
    default:
      return <input aria-label="value" value={String(row.value ?? "")} onChange={(e) => onChange(e.target.value)} />;
  }
}

/** Comma-separated values for `in`; keeps what is typed so a trailing comma survives until the next value. */
function ListInput({ value, onChange }: { value: unknown; onChange: (text: string) => void }) {
  const [text, setText] = useState(Array.isArray(value) ? value.join(", ") : "");
  return <input aria-label="value" placeholder="a, b, c" title="comma-separated" value={text}
    onChange={(e) => { setText(e.target.value); onChange(e.target.value); }} />;
}
