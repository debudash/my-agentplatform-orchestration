// Output Contract: pick a built-in one, or build custom fields (text, number, true/false, enum, list).
import { useState } from "react";
import { Contract, ContractField, errorsAt, FieldErrors } from "./form";
import { Errors } from "./Sections";

const TYPES: [ContractField["type"], string][] = [
  ["text", "text"], ["number", "number"], ["boolean", "true/false"], ["enum", "enum"], ["list", "list"],
];
const NEW_FIELD: ContractField = { name: "", type: "text", description: "", required: true, enum_values: [], item_type: "text" };

/** Comma-separated enum values; the raw text is kept so a trailing comma can be typed. */
function EnumValues({ values, onChange }: { values: string[]; onChange: (v: string[]) => void }) {
  const [raw, setRaw] = useState(values.join(", "));
  return <input aria-label="enum values" placeholder="a, b, c" value={raw} onChange={(e) => {
    setRaw(e.target.value); onChange(e.target.value.split(",").map((v) => v.trim()).filter(Boolean));
  }} />;
}

interface Props { contract: Contract; builtins: Contract[]; errors: FieldErrors; onChange: (c: Contract) => void }

export default function ContractEditor({ contract, builtins, errors, onChange }: Props) {
  const builtin = builtins.find((b) => b.name === contract.name && JSON.stringify(b) === JSON.stringify(contract));
  const fields = contract.fields;
  const setField = (i: number, patch: Partial<ContractField>) =>
    onChange({ ...contract, fields: fields.map((f, j) => (j === i ? { ...f, ...patch } : f)) });
  const pick = (value: string) => {
    if (value === "__custom") onChange({ ...contract, name: builtin ? `${contract.name}Custom` : contract.name });
    else onChange(structuredClone(builtins.find((b) => b.name === value)!));
  };
  return (
    <fieldset>
      <legend>Output Contract</legend>
      <label>Contract
        <select value={builtin ? builtin.name : "__custom"} onChange={(e) => pick(e.target.value)}>
          {builtins.map((b) => <option key={b.name} value={b.name}>{b.name}</option>)}
          <option value="__custom">custom…</option>
        </select>
      </label>
      <Errors messages={errorsAt(errors, "output_contract.name")} />
      {builtin ? (
        <ul className="contract-fields">{fields.map((f) => (
          <li key={f.name}><code>{f.name}</code> <span className="badge">{f.type}</span>{f.required ? "" : " (optional)"}
            {f.enum_values?.length ? <span className="meta"> {f.enum_values.join(" | ")}</span> : null}
            <span className="meta"> {f.description}</span></li>))}
        </ul>
      ) : <>
        <label>Name <input value={contract.name} onChange={(e) => onChange({ ...contract, name: e.target.value })} /></label>
        <table className="field-builder">
          <thead><tr><th>Field</th><th>Type</th><th>Description</th><th>Required</th><th>Values / items</th><th /></tr></thead>
          <tbody>{fields.map((f, i) => {
            const messages = errorsAt(errors, `output_contract.fields.${i}`);
            return (
              <tr key={i} className={messages.length ? "has-error" : ""}>
                <td><input aria-label="field name" value={f.name} placeholder="snake_case"
                  onChange={(e) => setField(i, { name: e.target.value })} /><Errors messages={messages} /></td>
                <td><select value={f.type} onChange={(e) => setField(i, { type: e.target.value as ContractField["type"] })}>
                  {TYPES.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select></td>
                <td><input value={f.description} onChange={(e) => setField(i, { description: e.target.value })} /></td>
                <td><input type="checkbox" checked={f.required} onChange={(e) => setField(i, { required: e.target.checked })} /></td>
                <td>{f.type === "enum" && <EnumValues values={f.enum_values ?? []} onChange={(enum_values) => setField(i, { enum_values })} />}
                  {f.type === "list" && <select aria-label="item type" value={f.item_type}
                    onChange={(e) => setField(i, { item_type: e.target.value as ContractField["item_type"] })}>
                    <option value="text">of text</option><option value="number">of numbers</option></select>}</td>
                <td><button type="button" onClick={() => onChange({ ...contract, fields: fields.filter((_, j) => j !== i) })}>✕</button></td>
              </tr>);
          })}</tbody>
        </table>
        <button type="button" onClick={() => onChange({ ...contract, fields: [...fields, { ...NEW_FIELD }] })}>Add field</button>
      </>}
      <label><input type="checkbox" checked={contract.requires_evidence}
        onChange={(e) => onChange({ ...contract, requires_evidence: e.target.checked })} /> Handoff must cite evidence IDs</label>
      <p className="meta">The Agent finishes its Step by submitting a Handoff in this shape; Workflow conditions branch on these fields.</p>
    </fieldset>
  );
}
