/** Line Hub services (brief 121). Read-only toward plant systems: publishing writes the line's own documents, never
 *  a PLC, MES or CMMS. Offline (no API configured) they run on the in-memory mock in ./mock. */
import { api, API_CONFIGURED, getActiveTenantId } from "@/lib/api";
import * as M from "./mock";
import type {
  AnswerSource, ChangeRequest, Decision, Handover, Hub, MainItem, OwnedList, Person, Project, Stewards, StewardIn,
  WorkItem, WorkItemIn,
} from "./types";

const enc = encodeURIComponent;
const pause = (ms = 150) => new Promise((r) => setTimeout(r, ms));
interface Page<T> { items: T[]; next_cursor: string | null }

export async function getHub(lineId: string): Promise<Hub> {
  if (!API_CONFIGURED) { await pause(); return M.mockHub(lineId); }
  return api.get<Hub>(`/lines/${enc(lineId)}/hub`);
}

export async function listMain(lineId: string, q?: string, kind?: string, machineId?: string): Promise<MainItem[]> {
  if (!API_CONFIGURED) { await pause(); return M.mockMain(lineId, q, kind); }
  const p = await api.get<Page<MainItem>>(`/lines/${enc(lineId)}/main`, { query: { q: q || undefined, kind: kind || undefined, machine_id: machineId, limit: 200 } });
  return p.items;
}

export async function getMain(id: string): Promise<MainItem> {
  if (!API_CONFIGURED) { await pause(); return M.mockMainItem(id); }
  return api.get<MainItem>(`/line-main/${enc(id)}`);
}

export async function suggestEdit(id: string, body: string, reason: string, yourName: string): Promise<ChangeRequest> {
  if (!API_CONFIGURED) { await pause(); return M.mockSuggest(id, body, reason, yourName); }
  return api.post<ChangeRequest>(`/line-main/${enc(id)}/suggest`, { body: { body, reason, your_name: yourName } });
}

export async function branchFromMain(id: string): Promise<WorkItem> {
  if (!API_CONFIGURED) { await pause(); return M.mockBranch(id); }
  return api.post<WorkItem>(`/line-main/${enc(id)}/branch`);
}

export async function answerSources(lineId: string, q: string): Promise<AnswerSource[]> {
  if (!API_CONFIGURED) { await pause(); return M.mockAnswerSources(lineId, q); }
  return (await api.get<{ sources: AnswerSource[] }>(`/lines/${enc(lineId)}/answer-sources`, { query: { q } })).sources;
}

export async function getStewards(lineId: string): Promise<Stewards> {
  if (!API_CONFIGURED) { await pause(); return M.mockStewards(lineId); }
  return api.get<Stewards>(`/lines/${enc(lineId)}/stewards`);
}

export async function saveStewards(lineId: string, stewards: StewardIn[]): Promise<Stewards> {
  if (!API_CONFIGURED) { await pause(); return M.mockSetStewards(lineId, stewards); }
  return api.put<Stewards>(`/lines/${enc(lineId)}/stewards`, { body: { stewards } });
}

export async function setAway(lineId: string, userId: string, from: string | null, until: string | null): Promise<Stewards> {
  if (!API_CONFIGURED) { await pause(); return M.mockSetAway(lineId, userId, from, until); }
  return api.put<Stewards>(`/lines/${enc(lineId)}/stewards/${enc(userId)}/away`, { body: { away_from: from, away_until: until } });
}

export async function listItems(opts: { mineOnly?: boolean; lineId?: string } = {}): Promise<WorkItem[]> {
  if (!API_CONFIGURED) { await pause(); return M.mockItems(opts); }
  return (await api.get<Page<WorkItem>>("/workspace/items", { query: { mine_only: opts.mineOnly || undefined, line_id: opts.lineId, limit: 200 } })).items;
}

export async function getItem(id: string): Promise<WorkItem> {
  if (!API_CONFIGURED) { await pause(); return M.mockItem(id); }
  return api.get<WorkItem>(`/workspace/items/${enc(id)}`);
}

export async function createItem(body: WorkItemIn): Promise<WorkItem> {
  if (!API_CONFIGURED) { await pause(); return M.mockCreateItem(body); }
  return api.post<WorkItem>("/workspace/items", { body });
}

export async function updateItem(id: string, patch: { title?: string; body?: string }): Promise<WorkItem> {
  if (!API_CONFIGURED) { await pause(); return M.mockUpdateItem(id, patch); }
  return api.patch<WorkItem>(`/workspace/items/${enc(id)}`, { body: patch });
}

export async function shareItem(id: string, visibility: "private" | "shared", sharedWith: string[]): Promise<WorkItem> {
  if (!API_CONFIGURED) { await pause(); return M.mockShare(id, visibility, sharedWith); }
  return api.put<WorkItem>(`/workspace/items/${enc(id)}/sharing`, { body: { visibility, shared_with: sharedWith } });
}

export async function listProjects(): Promise<Project[]> {
  if (!API_CONFIGURED) { await pause(); return M.mockProjects(); }
  return api.get<Project[]>("/workspace/projects");
}

export async function reviewQueue(): Promise<ChangeRequest[]> {
  if (!API_CONFIGURED) { await pause(); return M.mockReviewQueue(); }
  return (await api.get<Page<ChangeRequest>>("/workspace/reviews")).items;
}

export async function listChangeRequests(lineId: string): Promise<ChangeRequest[]> {
  if (!API_CONFIGURED) { await pause(); return M.mockChangeRequests(lineId); }
  return (await api.get<Page<ChangeRequest>>(`/lines/${enc(lineId)}/change-requests`, { query: { limit: 100 } })).items;
}

export async function getChangeRequest(id: string): Promise<ChangeRequest> {
  if (!API_CONFIGURED) { await pause(); return M.mockChangeRequest(id); }
  return api.get<ChangeRequest>(`/change-requests/${enc(id)}`);
}

export async function openChangeRequest(lineId: string, itemIds: string[], title: string, reason: string, yourName: string): Promise<ChangeRequest> {
  if (!API_CONFIGURED) { await pause(); return M.mockOpenCr(lineId, itemIds, title, reason, yourName); }
  return api.post<ChangeRequest>(`/lines/${enc(lineId)}/change-requests`, { body: { item_ids: itemIds, title, reason, your_name: yourName } });
}

export async function review(id: string, decision: Decision, comment: string | null): Promise<ChangeRequest> {
  if (!API_CONFIGURED) { await pause(); return M.mockReview(id, decision, comment); }
  return api.post<ChangeRequest>(`/change-requests/${enc(id)}/reviews`, { body: { decision, comment } });
}

export async function closeChangeRequest(id: string, reason: string): Promise<ChangeRequest> {
  if (!API_CONFIGURED) { await pause(); return M.mockClose(id, reason); }
  return api.post<ChangeRequest>(`/change-requests/${enc(id)}/close`, { body: { reason } });
}

export async function listPeople(): Promise<Person[]> {
  if (!API_CONFIGURED) return M.PEOPLE;
  const tid = getActiveTenantId();
  if (!tid) return [];
  const page = await api.get<Page<{ user_id: string; role: string }>>(`/tenants/${enc(tid)}/members`, { query: { limit: 200 } });
  return page.items.map((m) => ({ user_id: m.user_id, name: `Member ${m.user_id.slice(0, 8)}`, role: m.role }));
}

export async function ownedBy(userId: string): Promise<OwnedList> {
  if (!API_CONFIGURED) { await pause(); return M.mockOwned(userId); }
  return api.get<OwnedList>(`/line-hub/members/${enc(userId)}/owned`);
}

export async function handOver(from: string, to: string, toName: string): Promise<Handover> {
  if (!API_CONFIGURED) { await pause(); return M.mockHandover(from, to, toName); }
  return api.post<Handover>(`/line-hub/members/${enc(from)}/handover`, { body: { to_user: to, to_name: toName } });
}

export async function skipHandover(from: string, reason: string): Promise<Handover> {
  if (!API_CONFIGURED) { await pause(); return M.mockSkipHandover(from, reason); }
  return api.post<Handover>(`/line-hub/members/${enc(from)}/handover/skip`, { body: { reason } });
}
