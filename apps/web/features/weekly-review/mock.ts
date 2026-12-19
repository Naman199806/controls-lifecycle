/** Offline sample for the weekly review (no API configured). One packaging line, labelled sample everywhere; the newest
 *  week is "frozen" with one figure changed since, the older ones are live. Numbers are invented, not from a plant. */
import { sampleLine } from "../rollup/mock";
import type { Report, Review } from "./types";

const MONDAYS = ["2026-12-07", "2026-11-30", "2026-11-23", "2026-11-16", "2026-11-09", "2026-11-02", "2026-10-26", "2026-10-19", "2026-10-12", "2026-10-05", "2026-09-28", "2026-09-21"];

const isoWeek = (monday: string) => {
  const d = new Date(`${monday}T00:00:00Z`);
  const t = new Date(Date.UTC(d.getUTCFullYear(), d.getUTCMonth(), d.getUTCDate() + 3));
  const y = t.getUTCFullYear();
  const w = Math.ceil(((t.getTime() - Date.UTC(y, 0, 1)) / 86_400_000 + 1) / 7);
  return `${y}-W${String(Math.min(w, 53)).padStart(2, "0")}`;
};
const addDays = (iso: string, n: number) => new Date(Date.parse(`${iso}T00:00:00Z`) + n * 86_400_000).toISOString().slice(0, 10);

function report(lineId: string, monday: string, shift: number): Report {
  const base = `/lines/${lineId}`;
  const href = `${base}/kpis?from=${monday}&to=${addDays(monday, 6)}`;
  const src = (label: string, rows: number, h = href) => ({ label, href: h, rows });
  // the newest week of a line the roll-up also samples reads exactly what the roll-up reads (brief 273)
  const rolled = monday === MONDAYS[0] ? sampleLine(lineId) : undefined;
  const k = (key: "availability" | "performance" | "quality" | "oee", label: string, v0: number, last: number, avg: number) => {
    const v = rolled?.[key] ?? v0;
    return {
    key, label, unit: "%" as const, value: v + shift, last_week: last, avg_4w: avg, avg_weeks: 4,
    vs_last_points: Math.round((v + shift - last) * 1000) / 10, vs_avg_points: Math.round((v + shift - avg) * 1000) / 10,
    reference: "ISO 22400-2:2014; planned downtime excluded from availability", source: src("Production rows and stops of the week", 26),
    };
  };
  const losses = [
    ["E-STOP", "Infeed jam (E-STOP)", 142, 9], ["LBL", "Labeler web break", 96, 6], ["CIP", "Changeover: CIP late", 71, 3],
    ["NOREASON", "No reason given", 55, 11], ["FILL", "Filler low pressure", 38, 4],
  ] as const;
  const scale = rolled ? rolled.downtime_minutes / 424 : 1;      // the roll-up's downtime minutes for the same line and week
  const total = Math.round(424 * scale);
  return {
    version: 1, line_id: lineId, line_name: "Packaging line 2 (sample)", sample: true, generated_at: `${addDays(monday, 7)}T12:00:00Z`,
    reference: "ISO 22400-2:2014 KPIs via rules.shift.rollup; losses from rules.kpi.pareto; weeks run Monday to Monday in plant time.",
    week: { monday, sunday: addDays(monday, 6), label: isoWeek(monday), tz: "America/Chicago", start: `${monday}T06:00:00+00:00`, end: `${addDays(monday, 7)}T06:00:00+00:00`, hours: 168 },
    kpis: [k("availability", "Availability", 0.874, 0.861, 0.869), k("performance", "Performance", 0.912, 0.918, 0.915),
           k("quality", "Quality", 0.973, 0.971, 0.969), k("oee", "OEE", 0.776, 0.767, 0.77)],
    has_counts: true, unplanned_minutes: total, stops: 33,
    losses: {
      total_minutes: total, others_minutes: Math.round(22 * scale), reference: "Unplanned stop minutes by reason (Pareto), rules.kpi.pareto",
      items: losses.map(([key, label, m, n], i) => ({ rank: i + 1, key, label, minutes: Math.round(m * scale), stops: n, share: Math.round((m / 424) * 1e4) / 1e4,
        no_reason: key === "NOREASON", rows: Array.from({ length: Math.min(n, 3) }, (_, j) => `stops.csv row ${j + 2}`), rows_total: n,
        source: src("Stop rows with this reason", n, `${base}/data?from=${monday}&to=${addDays(monday, 6)}`) })),
    },
    fixes: {
      week_minutes: 64, month_minutes: 118, count: 2, reference: "Fix check rule (brief 185): the fault's stops in the 14 plant days before the fix against the days since.",
      source: src("Verified fix tickets", 2, `/tickets?line=${lineId}&status=verified`),
      items: [
        { ticket_id: "t-1042", number: "#1042", title: "Replace infeed jam sensor", fault: "E-STOP", done_at: `${addDays(monday, -9)}T20:00:00Z`, week_minutes: 41, month_minutes: 77, before_stops: 12, before_minutes: 168, after_stops: 2, after_minutes: 29, elapsed_days: 14, saved: 139, no_baseline: false, source: src("Ticket #1042 and the stops of E-STOP", 14, "/tickets/t-1042") },
        { ticket_id: "t-1051", number: "#1051", title: "Re-thread labeler web guide", fault: "LBL", done_at: `${addDays(monday, -3)}T20:00:00Z`, week_minutes: 23, month_minutes: 41, before_stops: 7, before_minutes: 84, after_stops: 1, after_minutes: 12, elapsed_days: 3, saved: 41, no_baseline: false, source: src("Ticket #1051 and the stops of LBL", 8, "/tickets/t-1051") },
      ],
    },
    tickets: { teams: [{ team: "Maintenance", opened: 5, closed: 4, overdue: 1 }, { team: "Controls", opened: 3, closed: 1, overdue: 2 }, { team: "Quality", opened: 1, closed: 1, overdue: 0 }], source: src("Tickets of this line", 9, `/tickets?line=${lineId}`) },
    projects: { at_risk: [{ id: "p-7", title: "New infeed guard", status: "in_progress", owner: "Ana Ruiz", due_date: "2026-12-01", reason: "Past its due date (2026-12-01)" }], source: src("Projects of this line", 1, `${base}/projects`) },
    book: { changes: [{ id: "bc-1", ref: "BC-14", title: "Changeover steps after CIP", published_at: `${addDays(monday, 2)}T15:00:00Z`, kind: "make_general" }], source: src("Line book changes", 1, `${base}/changes`) },
    reason_share: 0.82,
    trust: {
      state: "not_yet_trusted", reasons: ["Sample data: not from your plant"], gap_days: [], sample: true,
      coverage: { state: "coming_soon", value: null, min: 0.8 }, badges: { state: "coming_soon", items: [] },
    },
  };
}

export function sampleReview(lineId: string, week?: string | null): Review {
  const monday = (week && MONDAYS.find((m) => week >= m && week <= addDays(m, 6))) || MONDAYS[0];
  const newest = monday === MONDAYS[0];
  const r = report(lineId, monday, newest ? 0 : -0.004 * MONDAYS.indexOf(monday));
  return {
    line_id: lineId, plant_id: "p-sample", line_name: r.line_name, week: r.week as unknown as Review["week"],
    source: newest ? "snapshot" : "live", in_progress: false, report: r,
    frozen_at: newest ? `${addDays(monday, 7)}T12:00:00Z` : null,
    changed: newest ? [{ key: "downtime.minutes", was: 404, now: 426 }, { key: "loss.NOREASON", was: 33, now: 55 }] : [],
    weeks: MONDAYS.map((m, i) => ({ monday: m, label: isoWeek(m), snapshot: i < 3 })),
    next_snapshot_at: newest ? null : null,
  } as Review;
}
