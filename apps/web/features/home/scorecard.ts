/**
 * Plant scorecard rules (brief 104), for managers: one card per line. Every number comes from the line KPI report
 * (rules.kpi on the API) and the machines' downtime cost per hour; nothing is estimated by AI. Pure: unit-tested.
 *
 * Abnormal downtime (stated on the page): today's unplanned downtime is more than 2× the line's median daily
 * unplanned downtime over the previous 30 days. Needs at least 7 earlier days with production to judge; a line
 * with no history is never flagged.
 */
import type { KpiLoss, KpiOee, LineKpis } from "../kpis/types";

export const ABNORMAL_FACTOR = 2;
export const ABNORMAL_MIN_HISTORY_DAYS = 7;
export const ABNORMAL_RULE =
  "Abnormal downtime: today's unplanned downtime is more than 2× the line's median daily downtime over the previous 30 days (at least 7 days of history).";

export function median(xs: number[]): number | null {
  if (!xs.length) return null;
  const s = [...xs].sort((a, b) => a - b);
  const m = Math.floor(s.length / 2);
  return s.length % 2 ? s[m] : (s[m - 1] + s[m]) / 2;
}

const down = (d: KpiOee) => d.inputs?.unplanned_downtime_minutes ?? 0;
const produced = (d: KpiOee) => (d.inputs?.planned_production_minutes ?? 0) > 0;

export interface Abnormal { todayMinutes: number; medianMinutes: number | null; historyDays: number; abnormal: boolean }

/** `trend` is the daily OEE series, oldest first; its last day is today. */
export function abnormalDowntime(trend: KpiOee[]): Abnormal | null {
  if (!trend.length) return null;
  const today = trend[trend.length - 1];
  const history = trend.slice(Math.max(0, trend.length - 31), -1).filter(produced).map(down);
  const med = median(history);
  const todayMinutes = down(today);
  const abnormal = history.length >= ABNORMAL_MIN_HISTORY_DAYS && med != null && todayMinutes > ABNORMAL_FACTOR * med;
  return { todayMinutes, medianMinutes: med, historyDays: history.length, abnormal };
}

/** Unplanned downtime minutes in the last `days` days of the trend. */
export function recentDowntime(trend: KpiOee[], days = 7): number {
  return trend.slice(-days).reduce((n, d) => n + down(d), 0);
}

export interface Cost { cost: number | null; costedMinutes: number; totalMinutes: number }

/** Downtime cost = Σ machine stop minutes / 60 × that machine's downtime cost per hour. Machines without a rate are
 *  left out (and the card says how many minutes were costed); no rate at all gives null, never a made-up number. */
export function downtimeCost(byMachine: KpiLoss[], rates: Record<string, number | null | undefined>): Cost {
  let cost = 0, costed = 0, total = 0, any = false;
  for (const l of byMachine) {
    total += l.minutes;
    const rate = l.machine_id ? rates[l.machine_id] : null;
    if (rate != null && rate >= 0) { cost += (l.minutes / 60) * rate; costed += l.minutes; any = true; }
  }
  return { cost: any ? Math.round(cost) : null, costedMinutes: costed, totalMinutes: total };
}

export interface LineCard {
  lineId: string;
  lineName: string;
  plantName: string | null;
  hasData: boolean;
  oeeToday: number | null;
  oeeTrend: (number | null)[];
  downtimeHoursWeek: number;
  costWeek: Cost;
  topLoss: { label: string; minutes: number } | null;
  openIncidents: number;
  oldestIncidentAt: string | null;
  shift: string | null;
  abnormal: Abnormal | null;
}

export function lineCard(o: {
  lineId: string; lineName: string; plantName?: string | null;
  month: LineKpis | null; week: LineKpis | null;
  rates: Record<string, number | null | undefined>;
  incidents: { started_at: string }[];
  shift?: string | null;
}): LineCard {
  const trend = o.month?.trend ?? [];
  const hasData = (o.month?.data?.runs ?? 0) + (o.month?.data?.events ?? 0) > 0 || trend.some(produced);
  const top = o.week?.top_losses?.[0] ?? o.week?.pareto_reason?.[0] ?? null;
  const oldest = o.incidents.map((i) => i.started_at).sort()[0] ?? null;
  return {
    lineId: o.lineId, lineName: o.lineName, plantName: o.plantName ?? null, hasData,
    oeeToday: trend.length ? trend[trend.length - 1].oee : null,
    oeeTrend: trend.slice(-30).map((d) => d.oee),
    downtimeHoursWeek: Math.round((recentDowntime(trend, 7) / 60) * 10) / 10,
    costWeek: downtimeCost(o.week?.pareto_machine ?? [], o.rates),
    // The reason only: manager pages name what went wrong, not device or controller detail.
    topLoss: top ? { label: top.reason_text ?? top.label, minutes: Math.round(top.minutes) } : null,
    openIncidents: o.incidents.length, oldestIncidentAt: oldest,
    shift: o.shift ?? null,
    abnormal: abnormalDowntime(trend),
  };
}

/** Lines sorted by downtime cost this week (lines without a cost after, by downtime hours), then by name. */
export function sortCards(cards: LineCard[]): LineCard[] {
  return [...cards].sort((a, b) =>
    (b.costWeek.cost ?? -1) - (a.costWeek.cost ?? -1)
    || b.downtimeHoursWeek - a.downtimeHoursWeek
    || a.lineName.localeCompare(b.lineName));
}

export function money(n: number | null): string {
  return n == null ? "—" : `$${Math.round(n).toLocaleString("en-US")}`;
}

export function age(iso: string | null, now: Date = new Date()): string {
  if (!iso) return "—";
  const h = Math.max(0, (now.getTime() - new Date(iso).getTime()) / 3_600_000);
  return h < 1 ? "under 1 h" : h < 48 ? `${Math.round(h)} h` : `${Math.round(h / 24)} days`;
}

// ---- line filter (brief 104 addendum): managers choose lines too; the choice is remembered -------

export type LineFilter = { mode: "all" } | { mode: "pick"; ids: string[] };
export const LINE_FILTER_KEY = "cl.scorecard-lines.v1";

/** Parse a stored filter; anything unexpected means "all lines". */
export function parseLineFilter(raw: string | null): LineFilter {
  try {
    const v = raw ? JSON.parse(raw) : null;
    if (v?.mode === "pick" && Array.isArray(v.ids)) {
      const ids = v.ids.filter((x: unknown): x is string => typeof x === "string").slice(0, 200);
      if (ids.length) return { mode: "pick", ids };
    }
  } catch { /* fall through */ }
  return { mode: "all" };
}

/** Cards for the chosen lines. A pick that matches no line any more shows every line rather than nothing. */
export function filterCards<C extends { lineId: string }>(cards: C[], f: LineFilter): C[] {
  if (f.mode === "all") return cards;
  const want = new Set(f.ids);
  const got = cards.filter((c) => want.has(c.lineId));
  return got.length ? got : cards;
}
