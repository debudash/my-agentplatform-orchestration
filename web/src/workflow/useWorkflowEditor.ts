// The Workflow editor's state and server calls: load (or copy), debounced live validation, save, versions.
import { useEffect, useMemo, useRef, useState } from "react";
import { api, Schemas } from "../api/client";
import type { OperatorTable } from "./conditions";
import { emptySpec, Problem, requestErrorProblems, WorkflowSpec } from "./graph";

type Saved = { id: string; version: number } | null;
const VALIDATE_AFTER_MS = 400;

/** Turn an API error body into problems: catalog 422s carry `problems`, request-validation 422s carry `detail`. */
function errorProblems(err: unknown, spec: WorkflowSpec): Problem[] {
  const body = err as { problems?: Problem[]; detail?: unknown };
  if (body.problems?.length) return body.problems;
  return requestErrorProblems(body.detail, spec);
}

/** `id` is a Workflow id or "new"; `copyFrom` opens another Workflow (e.g. a template) as an unsaved copy. */
export function useWorkflowEditor(id: string | undefined, copyFrom: string | null) {
  const [spec, setSpec] = useState<WorkflowSpec>(emptySpec());
  const [saved, setSaved] = useState<Saved>(null);
  const [savedJson, setSavedJson] = useState("");
  const [agents, setAgents] = useState<Schemas["AgentOut"][]>([]);
  const [operators, setOperators] = useState<OperatorTable>({});
  const [versions, setVersions] = useState<Schemas["WorkflowVersionOut"][]>([]);
  const [problems, setProblems] = useState<Problem[]>([]);
  const [validatedJson, setValidatedJson] = useState("");
  const [message, setMessage] = useState("");
  const latest = useRef(0);

  const loadVersions = (workflowId: string) =>
    api.GET("/workflows/{workflow_id}/versions", { params: { path: { workflow_id: workflowId } } })
      .then(({ data }) => setVersions(data ?? []));

  useEffect(() => {
    api.GET("/agents").then(({ data }) => setAgents(data ?? []));
    api.GET("/contracts").then(({ data }) => setOperators(data?.operators_by_type ?? {}));
  }, []);

  useEffect(() => {
    const source = id && id !== "new" ? id : copyFrom;
    if (!source) return;
    api.GET("/workflows/{workflow_id}", { params: { path: { workflow_id: source } } }).then(({ data }) => {
      if (!data) return;
      if (id === "new") {
        setSpec({ ...data.spec, name: `${data.spec.name} (copy)` });
      } else {
        setSpec(data.spec); setSaved({ id: data.id, version: data.version }); setSavedJson(JSON.stringify(data.spec));
        loadVersions(data.id);
      }
    });
  }, [id, copyFrom]);

  const json = useMemo(() => JSON.stringify(spec), [spec]);
  useEffect(() => {  // stale answers are dropped
    const ticket = ++latest.current;
    const timer = setTimeout(async () => {
      const { data, error } = await api.POST("/workflows/validate", { body: spec });
      if (ticket !== latest.current) return;
      setProblems(error ? errorProblems(error, spec) : data ?? []);
      setValidatedJson(json);
    }, VALIDATE_AFTER_MS);
    return () => clearTimeout(timer);
  }, [json]);

  /** Save as a new Workflow or a new version. Returns the saved id, or null when refused. */
  async function save(): Promise<string | null> {
    setMessage("");
    const { data, error, response } = saved
      ? await api.PUT("/workflows/{workflow_id}", { params: { path: { workflow_id: saved.id } }, body: spec })
      : await api.POST("/workflows", { body: spec });
    if (error || !data) {
      if (response.status === 422) setProblems(errorProblems(error, spec));
      else setMessage(String((error as { detail?: unknown } | undefined)?.detail ?? response.statusText));
      return null;
    }
    setSaved({ id: data.id, version: data.version }); setSavedJson(JSON.stringify(data.spec)); setSpec(data.spec);
    setMessage(`Saved version ${data.version}.`);
    loadVersions(data.id);
    return data.id;
  }

  const checking = validatedJson !== json;
  const dirty = json !== savedJson;
  return {
    spec, change: (update: (s: WorkflowSpec) => WorkflowSpec) => setSpec((s) => update(s)),
    agents, operators, versions, problems, checking, dirty, saved, message, setMessage, save,
    canSave: dirty && !checking && problems.length === 0,
  };
}
