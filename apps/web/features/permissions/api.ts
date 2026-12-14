/** Permission, security and link calls. Offline (no API configured) they run on a labelled in-browser sample. */
import { API_CONFIGURED, api } from "@/lib/api";
import { MOCK_LINKS, MOCK_PERMISSIONS } from "./mock";
import { overridesFromMatrix } from "./logic";
import type { LinkItem, LinksView, MatrixRow, PermissionsView, Security } from "./types";

const pause = (ms: number) => new Promise((r) => setTimeout(r, ms));
let mockMatrix: MatrixRow[] | null = null;
let mockLinks: LinkItem[] | null = null;
let mockTimeout = 480;
const mm = () => (mockMatrix ??= structuredClone(MOCK_PERMISSIONS.matrix));
const ml = () => (mockLinks ??= structuredClone(MOCK_LINKS));

export async function getPermissions(): Promise<PermissionsView> {
  if (!API_CONFIGURED) { await pause(80); return { ...MOCK_PERMISSIONS, matrix: structuredClone(mm()) }; }
  return api.get<PermissionsView>("/settings/permissions");
}

export async function savePermissions(matrix: MatrixRow[]): Promise<MatrixRow[]> {
  const overrides = overridesFromMatrix(matrix);
  if (!API_CONFIGURED) { await pause(120); mockMatrix = structuredClone(matrix); return structuredClone(mockMatrix); }
  const r = await api.put<{ matrix: MatrixRow[] }>("/settings/permissions", { body: { overrides } });
  return r.matrix;
}

export async function getSecurity(plantId: string): Promise<Security> {
  if (!API_CONFIGURED) return { plant_id: plantId, session_timeout_minutes: mockTimeout, min: 15, max: 1440 };
  return api.get<Security>(`/plants/${plantId}/security`);
}

export async function saveSecurity(plantId: string, minutes: number): Promise<Security> {
  if (!API_CONFIGURED) { await pause(80); mockTimeout = minutes; return getSecurity(plantId); }
  return api.put<Security>(`/plants/${plantId}/security`, { body: { session_timeout_minutes: minutes } });
}

export async function listLinks(includeInactive = false): Promise<LinksView> {
  if (!API_CONFIGURED) {
    await pause(80);
    return { items: ml().filter((l) => includeInactive || l.status === "active"), defaults: { board_days: 30, guest_days: 7 } };
  }
  return api.get<LinksView>("/settings/links", { query: { include_inactive: includeInactive } });
}

export async function revokeLink(id: string): Promise<void> {
  if (!API_CONFIGURED) {
    await pause(80);
    mockLinks = ml().map((l) => (l.id === id ? { ...l, status: "revoked" as const, revoked_at: new Date().toISOString() } : l));
    return;
  }
  await api.delete(`/settings/links/${id}`);
}
