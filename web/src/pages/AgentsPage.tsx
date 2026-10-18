import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api, Schemas } from "../api/client";

export default function AgentsPage() {
  const [agents, setAgents] = useState<Schemas["AgentOut"][]>([]);
  const nav = useNavigate();
  useEffect(() => { api.GET("/agents").then(({ data }) => setAgents(data ?? [])); }, []);
  async function run(agentId: string) {
    const { data, error } = await api.POST("/runs", { body: { agent_id: agentId, input: {} } });
    if (error) alert(JSON.stringify(error)); else nav(`/runs/${data!.id}`);
  }
  return (
    <section>
      <h2>Agents <button type="button" onClick={() => nav("/agents/new")}>New agent</button></h2>
      <table>
        <thead><tr><th>Name</th><th>Role</th><th>Model</th><th>Tools</th><th>Skills</th><th>Contract</th><th>v</th><th /></tr></thead>
        <tbody>{agents.map((a) => (
          <tr key={a.id} className="clickable" title="Edit" onClick={() => nav(`/agents/${a.id}`)}>
            <td>{a.name}{(a.spec.channels ?? []).map((c) => <span key={c} className="badge" title="Answers this channel"> {c}</span>)}</td>
            <td>{a.spec.role}</td><td>{a.spec.model}</td>
            <td>{(a.spec.tools ?? []).join(", ")}</td>
            <td>{(a.spec.skills ?? []).map((s) => <span key={s} className="badge" title="Attached Skill">{s}</span>)}</td>
            <td>{a.spec.output_contract?.name}</td><td>{a.version}</td>
            <td><button onClick={(e) => { e.stopPropagation(); run(a.id); }}>Run</button></td>
          </tr>))}
        </tbody>
      </table>
    </section>
  );
}
