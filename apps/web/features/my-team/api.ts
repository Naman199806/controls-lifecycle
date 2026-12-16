/** Manager views client (brief 226). Read-only toward plant systems; offline it runs on ./mock. */
import { API_CONFIGURED, api } from "../../lib/api";
import * as M from "./mock";
import type { Department, Notes, PlantView, Prep, Rollup, SharedNote, Team, TeamProject, TeamQuery } from "./types";

export { API_CONFIGURED as TEAM_USES_API };
const enc = encodeURIComponent;
const pause = () => new Promise((r) => setTimeout(r, 120));

export async function getTeam(q: TeamQuery): Promise<Team> {
  if (!API_CONFIGURED) { await pause(); return M.mockTeam(q); }
  return api.get<Team>("/my-team", { query: { ...q } });
}
export async function getRollup(): Promise<Rollup> {
  if (!API_CONFIGURED) { await pause(); return M.mockRollup(); }
  return api.get<Rollup>("/my-team/rollup");
}
export async function getTeamProjects(): Promise<TeamProject[]> {
  if (!API_CONFIGURED) { await pause(); return M.mockProjects(); }
  return (await api.get<{ projects: TeamProject[] }>("/my-team/projects")).projects;
}
export async function getPlantView(plantId?: string): Promise<PlantView> {
  if (!API_CONFIGURED) { await pause(); return M.mockPlant(plantId); }
  return api.get<PlantView>("/my-team/departments", { query: { plant_id: plantId } });
}
export async function getDepartment(id: string, plantId?: string): Promise<Department> {
  if (!API_CONFIGURED) { await pause(); return M.mockDepartment(id); }
  return api.get<Department>(`/my-team/departments/${enc(id)}`, { query: { plant_id: plantId } });
}
export async function getPrep(personId: string): Promise<Prep> {
  if (!API_CONFIGURED) { await pause(); return M.mockPrep(personId); }
  return api.get<Prep>(`/my-team/one-on-one/${enc(personId)}`);
}
export async function saveNotes(personId: string, notes: string, updatedAt: string | null): Promise<Notes> {
  if (!API_CONFIGURED) { await pause(); return M.mockSaveNotes(personId, notes); }
  return api.put<Notes>(`/my-team/one-on-one/${enc(personId)}/notes`, { body: { notes, updated_at: updatedAt } });
}
export async function markMet(personId: string): Promise<Notes> {
  if (!API_CONFIGURED) { await pause(); return M.mockMet(personId); }
  return api.post<Notes>(`/my-team/one-on-one/${enc(personId)}/met`);
}
export async function getSharedNotes(): Promise<SharedNote[]> {
  if (!API_CONFIGURED) { await pause(); return M.mockShared(); }
  return (await api.get<{ items: SharedNote[] }>("/my-team/shared-notes")).items;
}
export async function saveSharedNotes(leaderId: string, notes: string, updatedAt: string | null): Promise<Notes> {
  if (!API_CONFIGURED) { await pause(); return M.mockSaveShared(leaderId, notes); }
  return api.put<Notes>(`/my-team/shared-notes/${enc(leaderId)}`, { body: { notes, updated_at: updatedAt } });
}
export async function setWeeklyNote(enabled: boolean): Promise<boolean> {
  if (!API_CONFIGURED) { await pause(); return M.mockWeekly(enabled); }
  return (await api.put<{ enabled: boolean }>("/my-team/weekly-note", { body: { enabled } })).enabled;
}
