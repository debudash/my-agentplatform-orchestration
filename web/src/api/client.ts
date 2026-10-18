// Typed API client generated from the OpenAPI contract (npm run gen:api). Never hand-edit schema.d.ts.
import createClient from "openapi-fetch";
import type { paths, components } from "./schema";

export type Schemas = components["schemas"];
export const API_BASE = "/api";

let currentUser = localStorage.getItem("yuno.user") ?? "ana";
export function getUser(): string { return currentUser; }
export function setUser(u: string): void { currentUser = u; localStorage.setItem("yuno.user", u); }

export const api = createClient<paths>({ baseUrl: API_BASE });
api.use({ onRequest({ request }) { request.headers.set("X-User", currentUser); return request; } });

export function streamUrl(runId?: string, after = 0): string {
  return runId ? `${API_BASE}/runs/${runId}/stream?after=${after}` : `${API_BASE}/stream`;
}

export const TERMINAL = ["completed", "failed", "rejected", "cancelled", "limit_exceeded", "approval_expired"];
