/** Weekly pilot check-in calls (brief 147). Platform admins only (scope `admin`). Offline (no API configured) they run
 *  on ./mock-data. Nothing here sends anything: the founder copies the text
 *  (logic.toPlainText, the mirror of GET /admin/pilots/{id}/text) into their own email. */
import { API_CONFIGURED, api } from "@/lib/api";
import { fetchAll } from "@/lib/api/paginate";
import { MOCK_PAGES, MOCK_PILOTS } from "./mock-data";
import type { PilotWeek, PilotWeekListItem } from "./types";

const enc = encodeURIComponent;
const pause = (ms: number) => new Promise((r) => setTimeout(r, ms));

export async function listLivePilots(): Promise<PilotWeekListItem[]> {
  if (!API_CONFIGURED) { await pause(200); return MOCK_PILOTS; }
  return fetchAll<PilotWeekListItem>((p, o) => api.get(p, o), "/admin/pilots", 200);
}

function mockPage(planId: string, week?: number): PilotWeek {
  const p = MOCK_PAGES[planId];
  if (!p) throw new Error("No live pilot with that id");
  if (week === undefined || week === p.week) return p;
  // Offline only: other weeks are not sampled; show the sampled week's numbers, honestly labelled.
  return { ...p, status_reason: `Sample data covers week ${p.week} only.` };
}

export async function getPilotWeek(planId: string, week?: number): Promise<PilotWeek> {
  if (!API_CONFIGURED) { await pause(200); return mockPage(planId, week); }
  return api.get<PilotWeek>(`/admin/pilots/${enc(planId)}`, { query: { week } });
}
