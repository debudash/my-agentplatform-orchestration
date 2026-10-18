import { NavLink, Route, Routes } from "react-router-dom";
import { useEffect, useState } from "react";
import { api, getUser, setUser } from "./api/client";
import AgentsPage from "./pages/AgentsPage";
import AgentEditorPage from "./pages/AgentEditorPage";
import RunsPage from "./pages/RunsPage";
import RunPage from "./pages/RunPage";
import SchedulesPage from "./pages/SchedulesPage";
import SkillsPage from "./pages/SkillsPage";
import ChannelsPage from "./pages/ChannelsPage";
import WorkflowsPage from "./pages/WorkflowsPage";
import WorkflowEditorPage from "./pages/WorkflowEditorPage";
import ApprovalsPage from "./pages/ApprovalsPage";
import MemoryPage from "./pages/MemoryPage";
import EvalsPage from "./pages/EvalsPage";
import OpsPage from "./pages/OpsPage";

const USERS = [
  { id: "ana", label: "ana (operator)" },
  { id: "ben", label: "ben (approver)" },
  { id: "admin", label: "admin (both)" },
];

export default function App() {
  const [user, setU] = useState(getUser());
  const [mode, setMode] = useState<string>("…");
  useEffect(() => {
    api.GET("/readyz").then(({ data }) => setMode((data as Record<string, string> | undefined)?.model_mode ?? "?"));
  }, []);
  return (
    <div className="shell">
      <header>
        <strong>Yuno Agent Platform</strong>
        <nav>
          <NavLink to="/" end>Runs</NavLink>
          <NavLink to="/agents">Agents</NavLink>
          <NavLink to="/skills">Skills</NavLink>
          <NavLink to="/workflows">Workflows</NavLink>
          <NavLink to="/schedules">Schedules</NavLink>
          <NavLink to="/channels">Channels</NavLink>
          <NavLink to="/approvals">Approvals</NavLink>
          <NavLink to="/memory">Memory</NavLink>
          <NavLink to="/evals">Evals</NavLink>
          <NavLink to="/ops">Ops</NavLink>
        </nav>
        <span className={`mode mode-${mode}`} title="Model gateway mode">model: {mode}</span>
        <label className="user">user
          <select value={user} onChange={(e) => { setUser(e.target.value); setU(e.target.value); location.reload(); }}>
            {USERS.map((u) => <option key={u.id} value={u.id}>{u.label}</option>)}
          </select>
        </label>
      </header>
      <main>
        <Routes>
          <Route path="/" element={<RunsPage />} />
          <Route path="/agents" element={<AgentsPage />} />
          <Route path="/skills" element={<SkillsPage />} />
          <Route path="/agents/:id" element={<AgentEditorPage />} />
          <Route path="/schedules" element={<SchedulesPage />} />
          <Route path="/workflows" element={<WorkflowsPage />} />
          <Route path="/workflows/:id" element={<WorkflowEditorPage />} />
          <Route path="/runs/:id" element={<RunPage />} />
          <Route path="/channels" element={<ChannelsPage />} />
          <Route path="/approvals" element={<ApprovalsPage />} />
          <Route path="/memory" element={<MemoryPage />} />
          <Route path="/evals" element={<EvalsPage />} />
          <Route path="/ops" element={<OpsPage />} />
        </Routes>
      </main>
    </div>
  );
}
