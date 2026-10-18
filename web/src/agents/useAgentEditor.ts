// State of the Agent editor: the spec being edited, what it can choose from, its history, and save/delete.
import { useEffect, useState } from "react";
import { api, Schemas } from "../api/client";
import { AgentSpec, cleanRules, EMPTY_SPEC, FieldErrors, fieldErrors, ToolInfo } from "./form";

export function useAgentEditor(id: string | undefined) {
  const isNew = !id || id === "new";
  const [spec, setSpec] = useState<AgentSpec>(EMPTY_SPEC);
  const [saved, setSaved] = useState<Schemas["AgentOut"] | null>(null);
  const [tools, setTools] = useState<ToolInfo[]>([]);
  const [models, setModels] = useState<Schemas["ModelsOut"] | null>(null);
  const [skills, setSkills] = useState<Schemas["SkillOut"][]>([]);
  const [contracts, setContracts] = useState<Schemas["OutputContract"][]>([]);
  const [versions, setVersions] = useState<Schemas["AgentVersionOut"][]>([]);
  const [runs, setRuns] = useState<Schemas["RunSummary"][]>([]);
  const [errors, setErrors] = useState<FieldErrors>({});
  const [message, setMessage] = useState("");
  const [dirty, setDirty] = useState(false);

  useEffect(() => {
    api.GET("/tools").then(({ data }) => setTools(data ?? []));
    api.GET("/models").then(({ data }) => setModels(data ?? null));
    api.GET("/contracts").then(({ data }) => setContracts(data?.contracts ?? []));
    api.GET("/skills").then(({ data }) => setSkills(data ?? []));
  }, []);

  async function loadHistory(agentId: string) {
    const [v, r] = await Promise.all([
      api.GET("/agents/{agent_id}/versions", { params: { path: { agent_id: agentId } } }),
      api.GET("/runs", { params: { query: { agent_id: agentId, limit: 20 } } }),
    ]);
    setVersions(v.data ?? []);
    setRuns(r.data ?? []);
  }

  useEffect(() => {
    if (isNew) return;
    api.GET("/agents/{agent_id}", { params: { path: { agent_id: id! } } }).then(({ data, error }) => {
      if (error || !data) { setMessage("Unknown Agent"); return; }
      setSaved(data); setSpec({ ...EMPTY_SPEC, ...data.spec }); loadHistory(data.id);
    });
  }, [id]);

  function change(patch: Partial<AgentSpec>) {
    setSpec((s) => ({ ...s, ...patch }));
    setDirty(true);
  }

  /** POST or PUT; returns the saved Agent's id, or null with field errors set. */
  async function save(): Promise<string | null> {
    const body = { ...spec, interaction_rules: cleanRules(spec, tools) };
    setSpec(body);  // error paths like "interaction_rules.0" index the list that was sent
    const { data, error } = saved
      ? await api.PUT("/agents/{agent_id}", { params: { path: { agent_id: saved.id } }, body })
      : await api.POST("/agents", { body });
    if (error || !data) {
      const { fields, message: m } = fieldErrors(error);
      setErrors(fields); setMessage(m);
      return null;
    }
    setErrors({}); setMessage(`Saved v${data.version}`); setDirty(false);
    setSaved(data); setSpec({ ...EMPTY_SPEC, ...data.spec }); loadHistory(data.id);
    return data.id;
  }

  /** True when deleted; a refusal (e.g. used by a Workflow) is shown as the message. */
  async function remove(): Promise<boolean> {
    if (!saved) return false;
    const { error } = await api.DELETE("/agents/{agent_id}", { params: { path: { agent_id: saved.id } } });
    if (error) { setMessage(fieldErrors(error).message); return false; }
    return true;
  }

  return { isNew, spec, change, saved, tools, models, contracts, skills, versions, runs, errors, message, dirty, save, remove };
}

export type AgentEditor = ReturnType<typeof useAgentEditor>;
