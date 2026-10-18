// The Agent editor: every AgentSpec field, server-side validation shown on the fields, and version history.
import { FormEvent } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import ContractEditor from "../agents/ContractEditor";
import HistoryPanel from "../agents/HistoryPanel";
import {
  ChannelsMemorySection, IdentitySection, LimitsSection, ModelSection, RuntimeSection, SkillsSection, ToolsSection,
} from "../agents/Sections";
import { useAgentEditor } from "../agents/useAgentEditor";

export default function AgentEditorPage() {
  const { id } = useParams();
  const nav = useNavigate();
  const ed = useAgentEditor(id);
  const { spec, change, errors } = ed;
  const count = Object.values(errors).flat().length;

  async function save(e: FormEvent) {
    e.preventDefault();
    const savedId = await ed.save();
    if (savedId && ed.isNew) nav(`/agents/${savedId}`, { replace: true });
  }

  async function remove() {
    if (!confirm(`Delete Agent ${spec.name}? Runs keep their history; Workflows that use it block the delete.`)) return;
    if (await ed.remove()) nav("/agents");
  }

  return (
    <section className="agent-editor">
      <div className="wf-toolbar">
        <Link to="/agents">← Agents</Link>
        <h2>{ed.isNew ? "New Agent" : spec.name}</h2>
        <span className="meta">{ed.saved ? `v${ed.saved.version}` : "not saved"}{ed.dirty && ed.saved ? " · unsaved changes" : ""}</span>
        {count > 0 && <span className="badge s-failed">{count} problem(s)</span>}
      </div>
      {ed.message && <p className={count || !ed.message.startsWith("Saved") ? "error" : "meta"}>{ed.message}</p>}
      <div className="agent-body">
        <form className="agent-form" onSubmit={save}>
          <IdentitySection spec={spec} errors={errors} onChange={change} isNew={ed.isNew} />
          <ModelSection spec={spec} errors={errors} onChange={change} models={ed.models} />
          <ToolsSection spec={spec} errors={errors} onChange={change} tools={ed.tools} />
          <ContractEditor contract={spec.output_contract!} builtins={ed.contracts} errors={errors}
            onChange={(output_contract) => change({ output_contract })} />
          <LimitsSection spec={spec} errors={errors} onChange={change} />
          <RuntimeSection spec={spec} errors={errors} onChange={change} />
          <SkillsSection spec={spec} errors={errors} onChange={change} skills={ed.skills} />
          <ChannelsMemorySection spec={spec} errors={errors} onChange={change} />
          <div className="agent-actions">
            <button type="submit">{ed.saved ? "Save new version" : "Create Agent"}</button>
            {ed.saved && <button type="button" onClick={remove}>Delete</button>}
          </div>
        </form>
        {ed.saved && <HistoryPanel agentId={ed.saved.id} name={ed.saved.name} versions={ed.versions} runs={ed.runs} />}
      </div>
    </section>
  );
}
