// all/any + predicate rows. Fields come from the source Agent's Output Contract; operators and values follow the type.
import {
  buildCondition, Condition, FieldOption, NO_VALUE_OPS, newRow, operatorsFor, Row, rowsFrom, updateRow,
} from "./conditions";

interface Props {
  condition: Condition | null | undefined;
  options: FieldOption[];
  onChange: (condition: Condition | null) => void;
}

export default function ConditionBuilder({ condition, options, onChange }: Props) {
  const mode = condition?.mode ?? "all";
  const rows = rowsFrom(condition);
  const emit = (next: Row[], nextMode = mode) => onChange(buildCondition(nextMode, next));
  const change = (i: number, patch: Partial<Row>) => emit(rows.map((r, j) => (j === i ? updateRow(r, patch, options) : r)));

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
        return (
          <div className="predicate" key={i}>
            <select aria-label="field" value={row.field} onChange={(e) => change(i, { field: e.target.value })}>
              {!option && <option value={row.field}>{row.field || "choose…"} (not in contract)</option>}
              {options.map((o) => <option key={o.path} value={o.path} title={o.description}>{o.path} · {o.kind}</option>)}
            </select>
            <select aria-label="operator" value={row.op} onChange={(e) => change(i, { op: e.target.value as Row["op"] })}>
              {operatorsFor(option?.kind).map((op) => <option key={op} value={op}>{op.replace("_", " ")}</option>)}
            </select>
            <ValueInput row={row} option={option} onChange={(value) => change(i, { value })} />
            <button type="button" title="remove" onClick={() => emit(rows.filter((_, j) => j !== i))}>×</button>
          </div>
        );
      })}
      <button type="button" disabled={!options.length} onClick={() => emit([...rows, newRow(options)])}>+ condition</button>
      {rows.length === 0 && <p className="meta">No condition: this edge always matches when it is checked.</p>}
    </div>
  );
}

function ValueInput({ row, option, onChange }: { row: Row; option?: FieldOption; onChange: (v: unknown) => void }) {
  if (NO_VALUE_OPS.includes(row.op)) return null;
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
    case "enum":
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
    default:
      return <input aria-label="value" value={String(row.value ?? "")} onChange={(e) => onChange(e.target.value)} />;
  }
}
