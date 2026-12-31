/**
 * Home by role (brief 173): three cards per role, each ending in one action. Every number comes from data the app
 * already has (line KPI report, incident list, work-order actions, spares recommendations, pilot week list); nothing
 * is estimated and no AI is involved. Pure: unit-tested.
 */
import type { KpiOee } from "../kpis/types";
import type { Role } from "../roles/logic";
import { minutesText as minutes } from "../metric-source/format";
import type { Downtime } from "@/components/metric/downtime-source";
import { recentDowntime } from "./scorecard";

export interface RoleCard {
  key: string;
  title: string;
  /** The one number or word the card leads with. */
  value: string;
  detail: string;
  action: { label: string; href: string };
  tone?: "ok" | "warn" | "bad";
}

const enc = encodeURIComponent;
const plural = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;

const down = (d: KpiOee) => d.inputs?.unplanned_downtime_minutes ?? 0;

export interface WeekVsBaseline { weekMinutes: number; baselineMinutes: number | null }

/** Unplanned minutes in the last 7 days, and the weekly baseline: the average day before them x 7 (needs 7 earlier days). */
export function weekVsBaseline(trend: KpiOee[], week?: Downtime | null, month?: Downtime | null): WeekVsBaseline {
  const weekMinutes = week ? week.minutes : recentDowntime(trend, 7);
  const before = trend.slice(0, Math.max(0, trend.length - 7));
  // Brief 357: with the server's downtime, the baseline is the rest of the month from the same record; a changed
  // record gives no baseline, never a converted one.
  const rest = week && month ? (week.source === month.source ? Math.max(0, month.minutes - week.minutes) : null)
    : before.reduce((n, d) => n + down(d), 0);
  const baselineMinutes = before.length >= 7 && rest != null ? (rest / before.length) * 7 : null;
  return { weekMinutes, baselineMinutes };
}

export interface LineWeek extends WeekVsBaseline { lineId: string; lineName: string; hasData: boolean }

/** Minutes above baseline (none without one): what ranks "the one line to look at". */
const excess = (l: LineWeek) => (l.baselineMinutes == null ? 0 : l.weekMinutes - l.baselineMinutes);

/** The line to look at: most minutes over its baseline, else the most downtime. Lines without data are skipped. */
export function lineToLookAt(lines: LineWeek[]): LineWeek | null {
  const withData = lines.filter((l) => l.hasData);
  return [...withData].sort((a, b) => excess(b) - excess(a) || b.weekMinutes - a.weekMinutes || a.lineName.localeCompare(b.lineName))[0] ?? null;
}

export interface PilotLite { plan_id: string; plant: string; line: string; status: "green" | "amber" | "red"; status_reason: string; week: number; weeks_total: number }

/** `pilot` null: none is running. Undefined: the pilot list is not this person's to read, so there is no card. */
export function managerCards(lines: LineWeek[], pilot: PilotLite | null | undefined): RoleCard[] {
  const withData = lines.filter((l) => l.hasData);
  const total = withData.reduce((n, l) => n + l.weekMinutes, 0);
  const base = withData.every((l) => l.baselineMinutes != null) && withData.length ? withData.reduce((n, l) => n + (l.baselineMinutes ?? 0), 0) : null;
  const look = lineToLookAt(lines);
  const diff = base == null ? null : Math.round(total - base);
  return [
    {
      key: "downtime", title: "Downtime this week",
      value: withData.length ? minutes(total) : "No data yet",
      detail: !withData.length ? "Import a line's MES exports to see its downtime."
        : diff == null ? `${plural(withData.length, "line")}; not enough history for a baseline yet.`
        : `${diff === 0 ? "Same as" : `${minutes(Math.abs(diff))} ${diff > 0 ? "more than" : "less than"}`} the usual ${minutes(base!)} across ${plural(withData.length, "line")}.`,
      action: { label: "See every line", href: "/lines" },
      tone: diff == null ? undefined : diff > 0 ? "bad" : "ok",
    },
    look ? {
      key: "look-at", title: "The line to look at", value: look.lineName,
      detail: look.baselineMinutes == null ? `${minutes(look.weekMinutes)} this week.`
        : `${minutes(look.weekMinutes)} this week against ${minutes(look.baselineMinutes)} usually.`,
      action: { label: "Open the line story", href: `/lines/${enc(look.lineId)}/story` },
      tone: excess(look) > 0 ? "bad" : undefined,
    } : {
      key: "look-at", title: "The line to look at", value: "None yet", detail: "No line has downtime data to compare.",
      action: { label: "Add data", href: "/add-data" },
    },
    ...(pilot === undefined ? [] : [(pilot ? {
      key: "pilot", title: "Pilot status", value: { green: "On track", amber: "Watch", red: "Off track" }[pilot.status],
      detail: `${pilot.line}, week ${pilot.week} of ${pilot.weeks_total}. ${pilot.status_reason}`,
      action: { label: "Open the pilot", href: `/admin/pilots/${enc(pilot.plan_id)}` },
      tone: pilot.status === "green" ? "ok" : pilot.status === "amber" ? "warn" : "bad",
    } : {
      key: "pilot", title: "Pilot status", value: "No pilot running", detail: "Start one to prove the downtime minutes you recover.",
      action: { label: "See the pilot plan", href: "/settings/plan" },
    }) satisfies RoleCard]),
  ];
}

export interface StopLite { id: string; title: string; href: string; owner_id: string | null; machine_id: string | null; fault_code: string | null; machine_name: string | null; status: string }
export interface WorkOrderLite { owner_id: string | null }
export interface SpareLite { catalog_number: string; priority: string; shortfall: number; max_criticality: number | null }

export interface RepeatFault { machine: string; code: string; count: number }

/** Machines with the same fault code stopping them twice or more (open, monitoring, resolved or closed). Biggest first. */
export function repeatFaults(stops: StopLite[], min = 2): RepeatFault[] {
  const by = new Map<string, RepeatFault>();
  for (const s of stops) {
    if (!s.fault_code || !s.machine_id) continue;
    const k = `${s.machine_id}|${s.fault_code}`;
    const cur = by.get(k) ?? { machine: s.machine_name ?? s.machine_id, code: s.fault_code, count: 0 };
    cur.count += 1;
    by.set(k, cur);
  }
  return [...by.values()].filter((r) => r.count >= min).sort((a, b) => b.count - a.count || a.machine.localeCompare(b.machine));
}

/** Spares at risk on critical machines: short of target and rated critical or high priority by the spares rules. */
export function sparesAtRisk(items: SpareLite[]): SpareLite[] {
  return items.filter((i) => i.shortfall > 0 && (i.priority === "critical" || i.priority === "high"));
}

const open = (s: StopLite) => s.status === "open" || s.status === "monitoring";

export function maintenanceCards(stops: StopLite[], workOrders: WorkOrderLite[], spares: SpareLite[]): RoleCard[] {
  const now = stops.filter(open);
  const unassigned = now.filter((s) => !s.owner_id);
  const woUn = workOrders.filter((w) => !w.owner_id).length;
  const first = unassigned[0] ?? now[0] ?? null;
  const repeats = repeatFaults(stops);
  const risk = sparesAtRisk(spares);
  return [
    {
      key: "stops", title: "Open stops", value: String(now.length),
      detail: now.length ? `${now.length - unassigned.length} assigned, ${unassigned.length} unassigned. ${plural(workOrders.length, "work order")} open (${woUn} unassigned).`
        : `Nothing is stopped. ${plural(workOrders.length, "work order")} open (${woUn} unassigned).`,
      action: first ? { label: "Open the stop", href: first.href } : { label: "See incidents", href: "/incidents" },
      tone: unassigned.length ? "bad" : now.length ? "warn" : "ok",
    },
    {
      key: "repeats", title: "Repeat faults", value: String(repeats.length),
      detail: repeats.length ? `${repeats[0].machine}: fault ${repeats[0].code} ${repeats[0].count} times.` : "No machine has stopped twice on the same fault.",
      action: repeats.length ? { label: `Review ${plural(repeats.length, "item")}`, href: "/incidents" } : { label: "See incidents", href: "/incidents" },
      tone: repeats.length ? "warn" : "ok",
    },
    {
      key: "spares", title: "Spares at risk", value: String(risk.length),
      detail: risk.length ? `${risk[0].catalog_number} is short on a critical machine${risk.length > 1 ? `, and ${risk.length - 1} more` : ""}.` : "Every critical part has its spare.",
      action: { label: risk.length ? `Review ${plural(risk.length, "item")}` : "See spares", href: "/spares" },
      tone: risk.length ? "bad" : "ok",
    },
  ];
}

export interface OwnerInput {
  lineId: string; lineName: string; hasData: boolean;
  todayMinutes: number; weekMinutes: number;
  topLoss: { label: string; minutes: number } | null;
  nextStep: { title: string } | null;
  openStops: StopLite[];
}

export function lineOwnerCards(o: OwnerInput | null): RoleCard[] {
  if (!o) {
    return [
      { key: "lost", title: "Minutes lost", value: "No line yet", detail: "Pick the line you own and Home opens on it.", action: { label: "Pick my lines", href: "/settings/lines" } },
      { key: "biggest", title: "Biggest loss", value: "None yet", detail: "Appears once your line has downtime data.", action: { label: "Add data", href: "/add-data" } },
      { key: "stops", title: "Open stops", value: "0", detail: "Appears once you have a line.", action: { label: "See incidents", href: "/incidents" } },
    ];
  }
  const line = `/lines/${enc(o.lineId)}`;
  const stops = o.openStops;
  return [
    {
      key: "lost", title: `Minutes lost on ${o.lineName}`,
      value: o.hasData ? `${minutes(o.todayMinutes)} today` : "No data yet",
      detail: o.hasData ? `${minutes(o.weekMinutes)} this week.` : "Import the line's MES exports to see its minutes lost.",
      action: o.hasData ? { label: "Open my line", href: line } : { label: "Add data", href: "/add-data" },
      tone: o.hasData && o.todayMinutes > 0 ? "warn" : undefined,
    },
    {
      key: "biggest", title: "Biggest loss", value: o.topLoss ? o.topLoss.label : "None recorded",
      detail: o.topLoss ? `${minutes(o.topLoss.minutes)} this week. ${o.nextStep ? `Next step: ${o.nextStep.title}.` : "No fix is proposed yet."}` : "No downtime recorded this week.",
      action: { label: "See the fix", href: `${line}/proposals` },
    },
    {
      key: "stops", title: "Open stops", value: String(stops.length),
      detail: stops.length ? `${stops[0].title}${stops.length > 1 ? `, and ${stops.length - 1} more` : ""}.` : "Nothing is stopped on your line.",
      action: stops.length ? { label: "Open the stop", href: stops[0].href } : { label: "See incidents", href: "/incidents" },
      tone: stops.length ? "bad" : "ok",
    },
  ];
}

export const ROLE_TITLE: Record<Role, string> = {
  manager: "What needs you today", maintenance: "What needs you today", "line-owner": "What needs you today",
  quality: "What needs you today", controls: "What needs you today",
};
