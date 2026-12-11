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
  if (week > p.week) throw new Error(`Week ${week} has not started yet.`);
  return earlierSampleWeek(p, week);
}

const shiftDays = (iso: string, days: number) => new Date(Date.parse(`${iso}T00:00:00Z`) + days * 86_400_000).toISOString().slice(0, 10);

/** Offline only: an earlier week built from the sampled week's "last week" column (week - 1); older weeks show no values. */
export function earlierSampleWeek(p: PilotWeek, week: number): PilotWeek {
  const back = p.week - week;
  const prev = back === 1;
  const criteria = p.criteria.map((c) => {
    const value = prev ? c.previous : null;
    const met = value != null && (c.direction === "at_most" ? value <= c.target : value >= c.target);
    return { ...c, value, previous: null, trend: (value == null ? "none" : "new") as PilotWeek["criteria"][number]["trend"],
      state: (value == null ? "not_started" : met ? "met" : "moving") as PilotWeek["criteria"][number]["state"],
      confirmed_met: null, last_evidence_at: null,
      reason: value == null ? `No sampled value in week ${week}.` : `${value} in week ${week}, toward ${c.target}.` };
  });
  return {
    ...p, week, is_current: false,
    window: { week, start: shiftDays(p.window.start, -7 * back), end: shiftDays(p.window.end, -7 * back) },
    as_of: shiftDays(p.window.end, -7 * back),
    criteria, impact: null,
    stops: { ...p.stops, logged: 0, handled_with_racklore: 0, open_at_end: 0, last_stop_at: null, handled_refs: [], not_handled_refs: [] },
    answers: { shown: prev ? (p.answers.previous_week_shown ?? 0) : 0, confirmed: 0, partly: 0, rejected: 0, unanswered: 0, previous_week_shown: null },
    gaps: [], flags: [], to_raise: [], status: "green",
    status_reason: `Sample data: week ${week} is built from the "last week" column of week ${p.week}; stops were not sampled.`,
  };
}

export async function getPilotWeek(planId: string, week?: number): Promise<PilotWeek> {
  if (!API_CONFIGURED) { await pause(200); return mockPage(planId, week); }
  return api.get<PilotWeek>(`/admin/pilots/${enc(planId)}`, { query: { week } });
}
