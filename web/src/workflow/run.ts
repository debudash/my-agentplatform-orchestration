// Starting a Run of a saved Workflow, shared by the Workflows list and the editor.
import { api } from "../api/client";

/** Parse a Run input typed as JSON; it must be an object. Throws an Error with a message for the user. */
export function parseRunInput(text: string): Record<string, unknown> {
  let value: unknown;
  try {
    value = JSON.parse(text.trim() || "{}");
  } catch {
    throw new Error("Run input must be valid JSON, e.g. {\"question\": \"why the spike?\"}");
  }
  if (typeof value !== "object" || value === null || Array.isArray(value)) throw new Error("Run input must be a JSON object");
  return value as Record<string, unknown>;
}

/** Start a Run and return its id. Throws an Error carrying the API's detail. */
export async function startWorkflowRun(workflowId: string, input: Record<string, unknown> = {}): Promise<string> {
  const { data, error } = await api.POST("/runs", { body: { workflow_id: workflowId, input } });
  if (error || !data) {
    const detail = (error as { detail?: unknown } | undefined)?.detail;
    throw new Error(typeof detail === "string" ? detail : JSON.stringify(detail ?? error));
  }
  return data.id;
}
