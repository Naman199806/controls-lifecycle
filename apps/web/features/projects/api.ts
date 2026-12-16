/** Engineering project services (brief 124). Read-only toward plant systems: nothing here writes to a PLC, MES or
 *  CMMS. Results and payback are computed by the API (rules.project_impact); offline (no API configured) they run on
 *  the sample data in ./mock, labelled as sample. */
import { api, API_CONFIGURED } from "@/lib/api";
import * as M from "./mock";
import type { Linkable, LinkKind, ProjectDetail, ProjectIn, ProjectList, Status } from "./types";

export { API_CONFIGURED as PROJECTS_USE_API };
const enc = encodeURIComponent;
const pause = (ms = 150) => new Promise((r) => setTimeout(r, ms));

export async function listLineProjects(lineId: string, status?: Status): Promise<ProjectList> {
  if (!API_CONFIGURED) { await pause(); return M.mockList({ lineId }, status); }
  return api.get<ProjectList>(`/lines/${enc(lineId)}/projects`, { query: { status, limit: 200 } });
}
export async function listPlantProjects(plantId: string, status?: Status): Promise<ProjectList> {
  if (!API_CONFIGURED) { await pause(); return M.mockList({ plantId }, status); }
  return api.get<ProjectList>(`/plants/${enc(plantId)}/projects`, { query: { status, limit: 200 } });
}
export async function getProject(id: string): Promise<ProjectDetail> {
  if (!API_CONFIGURED) { await pause(); return M.mockGet(id); }
  return api.get<ProjectDetail>(`/projects/${enc(id)}`);
}
export async function createProject(lineId: string, body: ProjectIn): Promise<ProjectDetail> {
  if (!API_CONFIGURED) { await pause(); return M.mockCreate(lineId, body); }
  return api.post<ProjectDetail>(`/lines/${enc(lineId)}/projects`, { body });
}
export async function updateProject(id: string, body: Partial<ProjectIn>): Promise<ProjectDetail> {
  if (!API_CONFIGURED) { await pause(); return M.mockUpdate(id, body); }
  return api.put<ProjectDetail>(`/projects/${enc(id)}`, { body });
}
export async function setStatus(id: string, status: Status, completedOn?: string, noResultReason?: string): Promise<ProjectDetail> {
  if (!API_CONFIGURED) { await pause(250); return M.mockStatus(id, status, completedOn, noResultReason); }
  return api.post<ProjectDetail>(`/projects/${enc(id)}/status`, { body: { status, completed_on: completedOn ?? null, no_result_reason: noResultReason ?? null } });
}
export async function recheckResult(id: string): Promise<ProjectDetail> {
  if (!API_CONFIGURED) { await pause(250); return M.mockRecheck(id); }
  return api.post<ProjectDetail>(`/projects/${enc(id)}/result-check`);
}
export async function addLink(id: string, kind: LinkKind, refId: string): Promise<ProjectDetail> {
  if (!API_CONFIGURED) { await pause(); return M.mockAddLink(id, kind, refId); }
  return api.post<ProjectDetail>(`/projects/${enc(id)}/links`, { body: { kind, ref_id: refId } });
}
export async function removeLink(id: string, linkId: string): Promise<ProjectDetail> {
  if (!API_CONFIGURED) { await pause(); return M.mockRemoveLink(id, linkId); }
  return api.delete<ProjectDetail>(`/projects/${enc(id)}/links/${enc(linkId)}`);
}
export async function addMilestone(id: string, title: string, dueDate: string): Promise<ProjectDetail> {
  if (!API_CONFIGURED) { await pause(); return M.mockAddMilestone(id, title, dueDate); }
  return api.post<ProjectDetail>(`/projects/${enc(id)}/milestones`, { body: { title, due_date: dueDate } });
}
export async function patchMilestone(milestoneId: string, patch: { done_on?: string | null; title?: string; due_date?: string }): Promise<ProjectDetail> {
  if (!API_CONFIGURED) { await pause(); return M.mockPatchMilestone(milestoneId, patch); }
  return api.put<ProjectDetail>(`/project-milestones/${enc(milestoneId)}`, { body: patch });
}
export async function deleteMilestone(milestoneId: string): Promise<ProjectDetail> {
  if (!API_CONFIGURED) { await pause(); return M.mockDeleteMilestone(milestoneId); }
  return api.delete<ProjectDetail>(`/project-milestones/${enc(milestoneId)}`);
}
export async function addUpdate(id: string, kind: "note" | "summary" | "next_steps", body: string, aiDrafted = false, aiModel: string | null = null): Promise<ProjectDetail> {
  if (!API_CONFIGURED) { await pause(); return M.mockAddUpdate(id, kind, body, aiDrafted, aiModel); }
  return api.post<ProjectDetail>(`/projects/${enc(id)}/updates`, { body: { kind, body, ai_drafted: aiDrafted, ai_model: aiModel } });
}

/** What a project can link to on a line: improvement proposals, roadmap scenarios, workspace drafts (ids only). */
export async function listLinkable(lineId: string): Promise<Linkable[]> {
  if (!API_CONFIGURED) { await pause(); return M.mockLinkable(); }
  const none = <T,>(p: Promise<T>, d: T) => p.catch(() => d);
  const [props, road, items] = await Promise.all([
    none(api.get<{ items: { id: string; title: string }[] }>(`/lines/${enc(lineId)}/proposals`, { query: { limit: 100 } }), { items: [] }),
    none(api.get<{ scenarios: { id: string; name: string }[] }>(`/lines/${enc(lineId)}/roadmap`), { scenarios: [] }),
    none(api.get<{ items: { id: string; title: string }[] }>("/workspace/items", { query: { line_id: lineId, limit: 100 } }), { items: [] }),
  ]);
  return [
    ...props.items.map((p) => ({ kind: "improvement_proposal" as const, id: p.id, title: p.title })),
    ...road.scenarios.map((s) => ({ kind: "roadmap_scenario" as const, id: s.id, title: s.name })),
    ...items.items.map((w) => ({ kind: "workspace_item" as const, id: w.id, title: w.title })),
  ];
}
