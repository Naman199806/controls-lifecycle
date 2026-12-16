/** Contribution client (brief 229). Offline (no API configured) it runs on ./mock. Read-only toward plant systems. */
import { API_CONFIGURED, api, createClient } from "@/lib/api";
import * as M from "./mock";
import type { AccessEntry, Contribution, Mode, Scope, Settings, Sort, Team } from "./types";

export { API_CONFIGURED as CONTRIBUTION_USES_API };
const pause = () => new Promise((r) => setTimeout(r, 80));
const at = (id: string) => `/contribution/people/${encodeURIComponent(id)}`;

export async function getSettings(): Promise<Settings> {
  if (!API_CONFIGURED) { await pause(); return M.mockSettings(); }
  return api.get<Settings>("/contribution/settings");
}
export async function saveSettings(mode: Mode): Promise<Settings> {
  if (!API_CONFIGURED) { await pause(); return M.mockSaveSettings(mode); }
  return api.put<Settings>("/contribution/settings", { body: { mode } });
}
export async function getRecord(id: string, period: string, view: "record" | "one_pager"): Promise<Contribution> {
  if (!API_CONFIGURED) { await pause(); return M.mockRecord(id, period, view); }
  return api.get<Contribution>(at(id), { query: { period, view } });
}
export async function saveNote(id: string, period: string, text: string): Promise<void> {
  if (!API_CONFIGURED) { await pause(); M.mockSaveNote(id, period, text); return; }
  await api.put(`${at(id)}/note`, { body: { period, text } });
}
export async function getAccess(id: string): Promise<AccessEntry[]> {
  if (!API_CONFIGURED) { await pause(); return M.mockAccess(id); }
  return (await api.get<{ items: AccessEntry[] }>(`${at(id)}/access`)).items;
}
export async function getTeam(period: string, scope: Scope, sort: Sort, cursor?: string): Promise<Team> {
  if (!API_CONFIGURED) { await pause(); return M.mockTeam(period, scope, sort); }
  return api.get<Team>("/contribution/team", { query: { period, scope, sort, cursor } });
}

/** Fetch a file and hand it to the browser. False offline: there is no PDF renderer without the API. */
async function download(path: string, query: Record<string, string>, filename: string): Promise<boolean> {
  if (!API_CONFIGURED) return false;
  let blob: Blob | null = null;
  // The shared client parses JSON; hand it a stub body on success and keep the file's bytes here.
  const client = createClient({
    fetch: async (input, init) => {
      const res = await fetch(input, init);
      if (!res.ok) return res;
      blob = await res.blob();
      return new Response("{}", { status: 200, headers: { "Content-Type": "application/json" } });
    },
  });
  await client.get(path, { query });
  if (!blob) return false;
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 10_000);
  return true;
}
export const downloadOnePager = (id: string, period: string) =>
  download(`${at(id)}/one-pager.pdf`, { period }, `one-pager-${period}.pdf`);
export const downloadTeam = (period: string, scope: Scope, sort: Sort, format: "pdf" | "zip") =>
  download("/contribution/team/one-pagers", { period, scope, sort, format }, `one-pagers-${period}.${format}`);
