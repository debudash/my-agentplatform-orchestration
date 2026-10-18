// The Agent editor's form sections. Each takes the spec, the field errors and a patch callback.
import type { Schemas } from "../api/client";
import {
  AgentSpec, errorsAt, errorsByItem, FieldErrors, LIMIT_FIELDS, numberOrNull, toggle, ToolInfo,
} from "./form";

export function Errors({ messages }: { messages?: string[] }) {
  if (!messages?.length) return null;
  return <ul className="problems">{messages.map((m) => <li key={m}>{m}</li>)}</ul>;
}

interface SectionProps { spec: AgentSpec; errors: FieldErrors; onChange: (patch: Partial<AgentSpec>) => void }

export function IdentitySection({ spec, errors, onChange, isNew }: SectionProps & { isNew: boolean }) {
  return (
    <fieldset>
      <legend>Identity</legend>
      <label>Name <input value={spec.name} disabled={!isNew} placeholder="e.g. Analyst"
        onChange={(e) => onChange({ name: e.target.value })} />
        {!isNew && <span className="meta">fixed after create; Workflows refer to it</span>}</label>
      <Errors messages={errorsAt(errors, "name")} />
      <label>Role <input className="grow" value={spec.role} placeholder="One line: what this Agent is for"
        onChange={(e) => onChange({ role: e.target.value })} /></label>
      <Errors messages={errorsAt(errors, "role")} />
      <label className="wide">System prompt
        <textarea rows={8} value={spec.system_prompt} onChange={(e) => onChange({ system_prompt: e.target.value })} />
      </label>
      <Errors messages={errorsAt(errors, "system_prompt")} />
    </fieldset>
  );
}

export function ModelSection({ spec, errors, onChange, models }: SectionProps & { models: Schemas["ModelsOut"] | null }) {
  const known = models?.models ?? [];
  const price = known.find((m) => m.name === spec.model);
  return (
    <fieldset>
      <legend>Model</legend>
      <label>Model
        <select value={spec.model} onChange={(e) => onChange({ model: e.target.value })}>
          {!price && <option value={spec.model}>{spec.model} (unknown)</option>}
          {known.map((m) => <option key={m.name} value={m.name}>{m.name}</option>)}
        </select>
        {price && <span className="meta">${price.input_usd_per_mtok} in / ${price.output_usd_per_mtok} out per million
          tokens (price table {models?.price_table_version})</span>}
      </label>
      <Errors messages={errorsAt(errors, "model")} />
      <label>Effort
        <select value={spec.effort} onChange={(e) => onChange({ effort: e.target.value as AgentSpec["effort"] })}>
          <option value="low">low</option><option value="medium">medium</option><option value="high">high</option>
        </select>
        <span className="meta">higher effort costs more tokens per Step</span>
      </label>
      <Errors messages={errorsAt(errors, "effort")} />
    </fieldset>
  );
}

export function ToolsSection({ spec, errors, onChange, tools }: SectionProps & { tools: ToolInfo[] }) {
  const allowed = spec.tools ?? [];
  const denied = spec.denied_tools ?? [];
  const rules = spec.interaction_rules ?? [];
  const toolErrors = errorsByItem(errors, "tools", allowed);
  const deniedErrors = errorsByItem(errors, "denied_tools", denied);
  const ruleErrors = errorsByItem(errors, "interaction_rules", rules.map((r) => r.tool));
  const autonomous = (name: string) => rules.find((r) => r.tool === name)?.autonomous ?? true;
  const setAutonomous = (name: string, on: boolean) =>
    onChange({ interaction_rules: [...rules.filter((r) => r.tool !== name), { tool: name, autonomous: on }] });
  const unknown = [...allowed, ...denied].filter((n) => !tools.some((t) => t.name === n));
  return (
    <fieldset>
      <legend>Tools and Interaction Rules</legend>
      <p className="meta">The allowlist is enforced by the tool server on every call. <code>submit_handoff</code> is
        always available.</p>
      <table className="tool-table">
        <thead><tr><th>Allow</th><th>Tool</th><th>Kind</th><th>Interaction Rule</th><th>Deny</th></tr></thead>
        <tbody>{tools.map((t) => {
          const on = allowed.includes(t.name);
          const messages = [...(toolErrors.get(t.name) ?? []), ...(deniedErrors.get(t.name) ?? []),
            ...(ruleErrors.get(t.name) ?? [])];
          return (
            <tr key={t.name} className={messages.length ? "has-error" : ""}>
              <td><input type="checkbox" aria-label={`allow ${t.name}`} checked={on}
                onChange={(e) => onChange({ tools: toggle(allowed, t.name, e.target.checked) })} /></td>
              <td><code>{t.name}</code><div className="meta tool-desc">{t.description}</div><Errors messages={messages} /></td>
              <td>{t.side_effecting ? <span className="badge s-pending">side-effecting</span>
                : t.read_only ? <span className="badge s-completed">read-only</span>
                  : <span className="badge">writes a proposal</span>}</td>
              <td>{!on ? <span className="meta">—</span> : t.side_effecting
                ? <span className="badge s-pending locked" title="Decision C3: Interaction Rules can't loosen this">
                  🔒 always needs approval</span>
                : <label><input type="checkbox" checked={autonomous(t.name)}
                  onChange={(e) => setAutonomous(t.name, e.target.checked)} /> autonomous</label>}</td>
              <td><input type="checkbox" aria-label={`deny ${t.name}`} checked={denied.includes(t.name)}
                onChange={(e) => onChange({ denied_tools: toggle(denied, t.name, e.target.checked) })} /></td>
            </tr>);
        })}</tbody>
      </table>
      {unknown.length > 0 && <p className="error">Not platform tools: {unknown.join(", ")}. Untick them to save.
        {unknown.map((n) => <button key={n} type="button" className="link" onClick={() => onChange({
          tools: allowed.filter((x) => x !== n), denied_tools: denied.filter((x) => x !== n) })}> remove {n}</button>)}</p>}
      <p className="meta">Denied wins over allowed. Side-effecting Tools only create a Proposed Action, which a human
        approves before anything changes.</p>
    </fieldset>
  );
}

export function LimitsSection({ spec, errors, onChange }: SectionProps) {
  const limits = spec.limits ?? {};
  return (
    <fieldset>
      <legend>Limits</legend>
      <p className="meta">Blank inherits. The lowest of the platform ceiling, the Workflow and this Agent applies.</p>
      <div className="limits-grid">{LIMIT_FIELDS.map(([key, label, step, unit]) => (
        <label key={key}>{label}
          <input type="number" step={step} value={limits[key] ?? ""} placeholder="inherit"
            onChange={(e) => onChange({ limits: { ...limits, [key]: numberOrNull(e.target.value) } })} />
          <span className="meta">{unit}</span>
          <Errors messages={errorsAt(errors, `limits.${key}`)} />
        </label>))}
      </div>
    </fieldset>
  );
}

export function RuntimeSection({ spec, errors, onChange }: SectionProps) {
  return (
    <fieldset>
      <legend>Runtime profile</legend>
      <label><input type="radio" checked={spec.runtime_profile === "standard"}
        onChange={() => onChange({ runtime_profile: "standard" })} /> standard
        <span className="meta">platform tools only, no shell</span></label>
      <label><input type="radio" checked={spec.runtime_profile === "sandboxed"}
        onChange={() => onChange({ runtime_profile: "sandboxed" })} /> sandboxed
        <span className="meta">may use the shell and edit files, so it runs on the separate sandbox runtime
          (opencode-sandbox), never the standard one. Give it only to Agents that need shell access.</span></label>
      <Errors messages={errorsAt(errors, "runtime_profile")} />
    </fieldset>
  );
}

export function SkillsSection({ spec, errors }: SectionProps) {
  return (
    <fieldset>
      <legend>Skills</legend>
      {(spec.skills ?? []).length > 0
        ? <p>Attached: {(spec.skills ?? []).map((s) => <span key={s} className="badge">{s}</span>)}</p>
        : <p className="meta">No Skills attached.</p>}
      <p className="meta">Choosing Skills arrives with the Skills slice (S10); attached Skills are kept when you save.</p>
      <Errors messages={errorsAt(errors, "skills")} />
    </fieldset>
  );
}

export function ChannelsMemorySection({ spec, errors, onChange }: SectionProps) {
  const channels = spec.channels ?? [];
  return (
    <fieldset>
      <legend>Channels and Conversation Memory</legend>
      <label><input type="checkbox" checked={channels.includes("telegram")}
        onChange={(e) => onChange({ channels: toggle(channels, "telegram", e.target.checked) })} /> answers Telegram
        <span className="meta">the most recently saved Agent with Telegram answers it, unless CHANNEL_AGENT is set</span>
      </label>
      <Errors messages={errorsAt(errors, "channels")} />
      <label>Keep conversation for
        <input type="number" min={0.1} step={0.5} placeholder="platform default"
          value={spec.conversation_retention_hours ?? ""}
          onChange={(e) => onChange({ conversation_retention_hours: numberOrNull(e.target.value) })} /> hours</label>
      <Errors messages={errorsAt(errors, "conversation_retention_hours")} />
      <label>Remember up to
        <input type="number" min={0} max={50} step={1} placeholder="platform default"
          value={spec.conversation_max_exchanges ?? ""}
          onChange={(e) => onChange({ conversation_max_exchanges: numberOrNull(e.target.value) })} /> exchanges</label>
      <Errors messages={errorsAt(errors, "conversation_max_exchanges")} />
    </fieldset>
  );
}
