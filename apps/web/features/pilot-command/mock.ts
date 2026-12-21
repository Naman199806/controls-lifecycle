/** Sample pilots for offline (mock) mode (brief 306). Synthetic: no real plant, company or person. */
import type { CommandItem, CommandNote, CommandPage } from "./types";

const SOUTH = "0190a1b2-0000-7000-8000-000000000002";
const NORTH = "0190a1b2-0000-7000-8000-000000000001";
const RULES = "Racklore pilot command rules 306-1. Sample data.";

const SOUTH_PAGE: CommandPage = {
  plan_id: SOUTH, tenant: "Lakeside Beverages", plant: "Plant South", line: "Bottling line 1",
  start: "2026-10-19", end: "2026-11-17", ended: false, as_of: "2026-11-13", week: 4, weeks_total: 5, status: "red",
  data: { state: "stale", newest_data_at: "2026-11-13T05:40:00Z", connections_on: 2, connections_fresh: 0,
    collector_heartbeat_at: "2026-11-13T11:55:00Z", collectors: 1, guard_fires_7d: 2, last_guard_at: "2026-11-12T22:10:00Z" },
  adoption: {
    roles: [
      { name: "Engineers", people: 2, active: 2, last_active_on: "2026-11-13" },
      { name: "Maintenance", people: 4, active: 0, last_active_on: "2026-11-06" },
      { name: "Operators", people: 9, active: 5, last_active_on: "2026-11-13" },
    ],
    teams: [{ name: "Maintenance", people: 4, active: 0, last_active_on: "2026-11-06" }],
    this_week: { captures: 6, tickets_closed: 2, cmms_closed: 1, handovers_signed: 7 },
    pilot_to_date: { captures: 41, tickets_closed: 13, cmms_closed: 9, handovers_signed: 38 },
    review_held_this_week: false, reviews_held: 2, full_weeks: 3,
  },
  value: {
    baseline_from: "2026-09-19", baseline_to: "2026-10-18", baseline_locked: true,
    now_from: "2026-10-19", now_to: "2026-11-13",
    kpis: [
      { key: "downtime_minutes", label: "Stop minutes per 30 days", unit: "min", baseline: 612, now: 741, change_pct: 21.1, direction: "worse" },
      { key: "stops", label: "Stops per 30 days", unit: "stops", baseline: 34, now: 35, change_pct: 2.9, direction: "flat" },
      { key: "mttr", label: "Mean time to repair", unit: "min", baseline: 18, now: 21.2, change_pct: 17.8, direction: "worse" },
      { key: "repeat_stops", label: "Repeat stops per 30 days", unit: "stops", baseline: 11, now: 9.2, change_pct: -16.4, direction: "better" },
    ],
    criteria: [{ key: "mttr_repeat_faults", label: "Cuts mean time to repair on repeat faults by at least 20%", target: 20,
      unit: "percent", value: 8, looks_met: false, confirmed_met: null }],
    recovered_minutes: -96, confidence: "low",
    confidence_words: "Low: only 2 clean weeks and 17 pilot stops in them. Treat this as a first read, not a result.",
    message: "96 minutes lost (downtime went up) over 2 clean weeks.",
  },
  support: { open_tickets: 7, urgent_tickets: 1, overdue_tickets: 2, requests_open: 2, requests_unanswered: 1,
    requests_total: 5, median_first_reply_hours: 3.5, oldest_unanswered_hours: 26 },
  risks: [
    { rule: "no_data", severity: "red", message: "No data since 13 Nov 05:40 UTC, 4 hours or more.",
      action: "Check the collector and connections", href: "/admin/health" },
    { rule: "no_weekly_review", severity: "amber", message: "No weekly review has been held this week.",
      action: "Book it from the weekly check-in", href: `/admin/pilots/${SOUTH}` },
    { rule: "role_inactive", severity: "amber", message: "Maintenance: nothing since 06 Nov (5 days or more).",
      action: "Raise it on the weekly call", href: `/admin/pilots/${SOUTH}` },
    { rule: "kpi_worse", severity: "red", message: "Stop minutes per 30 days is worse than the baseline by 21.1%: 612 before, 741 now.",
      action: "Go through the stops on the weekly check-in", href: `/admin/pilots/${SOUTH}` },
  ],
  checklist: [
    { key: "criteria", label: "Agreed success criteria confirmed met", state: "unknown", detail: "0 of 1 confirmed met, 0 confirmed not met." },
    { key: "data", label: "Data arriving from the line", state: "no_go", detail: "No data for 4 hours or more." },
    { key: "reviews", label: "Weekly review held (at most one week missed)", state: "go", detail: "Held in 2 of 3 full weeks." },
    { key: "adoption", label: "Every role on the line active", state: "no_go", detail: "Quiet: Maintenance." },
    { key: "value", label: "Downtime recovered against the locked baseline", state: "no_go", detail: "96 minutes lost (downtime went up) over 2 clean weeks." },
    { key: "support", label: "Every request to Racklore answered", state: "no_go", detail: "1 request waiting for a reply." },
  ],
  decision: "no_go", rules_source: RULES,
};

const NORTH_PAGE: CommandPage = {
  ...SOUTH_PAGE, plan_id: NORTH, tenant: "Synthetic Foods", plant: "Plant North", line: "Filler line 3", status: "green",
  data: { state: "ok", newest_data_at: "2026-11-13T11:58:00Z", connections_on: 1, connections_fresh: 1,
    collector_heartbeat_at: "2026-11-13T11:59:00Z", collectors: 1, guard_fires_7d: 0, last_guard_at: null },
  adoption: { ...SOUTH_PAGE.adoption, review_held_this_week: true, reviews_held: 3,
    roles: [{ name: "Operators", people: 6, active: 4, last_active_on: "2026-11-13" }], teams: [] },
  value: { ...SOUTH_PAGE.value, kpis: [], criteria: [], recovered_minutes: null, confidence: "none", baseline_locked: false,
    confidence_words: "No baseline was locked before go-live, so there is no before-and-after to lean on.",
    message: "Capture the baseline on the pilot tracker; only one fixed before go-live can be compared." },
  support: { open_tickets: 2, urgent_tickets: 0, overdue_tickets: 0, requests_open: 0, requests_unanswered: 0,
    requests_total: 0, median_first_reply_hours: null, oldest_unanswered_hours: null },
  risks: [],
  checklist: [
    { key: "criteria", label: "Agreed success criteria confirmed met", state: "unknown", detail: "No success criteria are agreed on the pilot plan." },
    { key: "data", label: "Data arriving from the line", state: "go", detail: "Data arrived in the last 4 hours." },
    { key: "reviews", label: "Weekly review held (at most one week missed)", state: "go", detail: "Held in 3 of 3 full weeks." },
    { key: "adoption", label: "Every role on the line active", state: "go", detail: "No role has been quiet for 5 days." },
    { key: "value", label: "Downtime recovered against the locked baseline", state: "unknown", detail: "Capture the baseline on the pilot tracker; only one fixed before go-live can be compared." },
    { key: "support", label: "Every request to Racklore answered", state: "go", detail: "Nothing is waiting for a reply." },
  ],
  decision: "not_yet",
};

export const MOCK_PAGES: Record<string, CommandPage> = { [SOUTH]: SOUTH_PAGE, [NORTH]: NORTH_PAGE };

export const MOCK_ITEMS: CommandItem[] = [NORTH_PAGE, SOUTH_PAGE].map((p) => ({
  plan_id: p.plan_id, tenant: p.tenant, plant: p.plant, line: p.line, start: p.start, end: p.end, ended: p.ended,
  week: p.week, weeks_total: p.weeks_total, status: p.status, risks: p.risks.length,
  top_risk: p.risks[0]?.message ?? null, decision: p.decision,
}));

export function mockNote(p: CommandPage): CommandNote {
  const roles = p.adoption.roles.map((r) => `- ${r.name}: ${r.active} of ${r.people} active`).join("\n");
  return {
    subject: `${p.plant} · ${p.line}: pilot week ${p.week} of ${p.weeks_total}`,
    text: `Hello,\n\nHere is week ${p.week} of ${p.weeks_total} of the pilot on ${p.line}.\n\nUse this week\n${roles}\n\nResults against the baseline\n- ${p.value.message}\n- Confidence: ${p.value.confidence_words}\n\nRegards,\nRacklore`,
    written_by: "Fixed rules, from the records. No AI wording.",
    sent_by_racklore: false,
  };
}
