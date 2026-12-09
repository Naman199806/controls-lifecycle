/** Line members services (brief 128). Read-only toward plant systems. Offline (no API configured) they run on the
 *  in-memory mock in ./mock. */
import { api, API_CONFIGURED, getActiveTenantId } from "@/lib/api";
import * as M from "./mock";
import type { LineMainSource, LineMember, LineMemberIn, LineMemberRole, LineMembers, MyLineAccess, Person } from "./types";

const enc = encodeURIComponent;
const pause = (ms = 120) => new Promise((r) => setTimeout(r, ms));

export async function getMembers(lineId: string): Promise<LineMembers> {
  if (!API_CONFIGURED) { await pause(); return M.mockMembers(lineId); }
  return api.get<LineMembers>(`/lines/${enc(lineId)}/members`);
}

export async function addMember(lineId: string, body: LineMemberIn): Promise<LineMember> {
  if (!API_CONFIGURED) { await pause(); return M.mockAdd(lineId, body); }
  return api.post<LineMember>(`/lines/${enc(lineId)}/members`, { body });
}

export async function updateMember(id: string, patch: { role?: LineMemberRole; until?: string | null; clear_until?: boolean }): Promise<LineMember> {
  if (!API_CONFIGURED) { await pause(); return M.mockUpdate(id, { role: patch.role, until: patch.clear_until ? null : patch.until }); }
  return api.patch<LineMember>(`/line-members/${enc(id)}`, { body: patch });
}

export async function removeMember(id: string): Promise<void> {
  if (!API_CONFIGURED) { await pause(); return M.mockRemove(id); }
  await api.delete(`/line-members/${enc(id)}`);
}

export async function setEveryoneReads(everyone: boolean): Promise<boolean> {
  if (!API_CONFIGURED) { await pause(); return M.mockSetAccess(everyone); }
  return (await api.put<{ everyone_reads_every_line: boolean }>("/line-access", { body: { everyone_reads_every_line: everyone } })).everyone_reads_every_line;
}

export async function myAccess(lineId: string): Promise<MyLineAccess> {
  if (!API_CONFIGURED) { await pause(); return M.mockMyAccess(lineId, "u-erin"); }
  return api.get<MyLineAccess>(`/lines/${enc(lineId)}/access/me`);
}

/** "Line main for this machine": its own items, then line-wide ones, then the person's own drafts (labelled). */
export async function machineLineMain(machineId: string): Promise<LineMainSource[]> {
  if (!API_CONFIGURED) { await pause(); return M.MOCK_LINE_MAIN; }
  return (await api.get<{ items: LineMainSource[] }>(`/machines/${enc(machineId)}/line-main`)).items;
}

export async function listPeople(): Promise<Person[]> {
  if (!API_CONFIGURED) return M.PEOPLE;
  const tid = getActiveTenantId();
  if (!tid) return [];
  const page = await api.get<{ items: { user_id: string; role: string }[] }>(`/tenants/${enc(tid)}/members`, { query: { limit: 200 } });
  return page.items.map((m) => ({ user_id: m.user_id, name: `Member ${m.user_id.slice(0, 8)}`, role: m.role }));
}
