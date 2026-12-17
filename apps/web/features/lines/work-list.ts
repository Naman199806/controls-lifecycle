/**
 * Line › Work (brief 143): one list of stops, work orders and PMs due for a line, filtered by chips (open, mine,
 * this week, by machine). Read from the existing lists (incidents, the CMMS work orders, PM tasks, incident
 * actions); this only merges, orders and filters them. Read-only. Pure: unit-tested.
 */
import type { ActionItem, Incident } from "../incidents/types";
import { pmDue, type DueState } from "../machines/pm-due";
import type { PmTask } from "../pm/types";
import type { WorkOrder } from "../work-orders/types";

import { minutesText } from "../metric-source/format";

export type WorkKind = "stop" | "work_order" | "pm" | "action";

export interface WorkItem {
  key: string;
  kind: WorkKind;
  title: string;
  /** "Line down · E-101", "Overdue 3 days", "Opened by the CMMS". */
  detail: string | null;
  machineId: string | null;
  machineName: string | null;
  /** When it started or is due (ISO). Drives "this week" and the order. */
  at: string | null;
  open: boolean;
  ownerId: string | null;
  href: string;
  /** Sort rank inside the list: lower first. Open stops, then overdue PMs and actions, then the rest. */
  rank: number;
}

export const WORK_KIND_LABEL: Record<WorkKind, string> = { stop: "Stop", work_order: "Work order", pm: "PM due", action: "Action" };

const enc = encodeURIComponent;
const DAY = 86_400_000;

export interface WorkSources {
  lineId: string;
  machines: { id: string; name: string }[];
  incidents?: Incident[];
  workOrders?: WorkOrder[];
  pms?: PmTask[];
  actions?: ActionItem[];
  today: Date | string;
}

const DUE_TEXT: Partial<Record<DueState, (late: number | null, on: string | null) => string>> = {
  overdue: (late) => `Overdue ${late} day${late === 1 ? "" : "s"}`,
  today: () => "Due today",
  soon: (_l, on) => `Due ${on}`,
  never_done: () => "Never recorded as done",
};

/** Everything on this line that needs doing or happened recently, newest and most urgent first. */
export function buildWorkList(src: WorkSources): WorkItem[] {
  const mine = new Set(src.machines.map((m) => m.id));
  const name = (id: string | null | undefined) => (id ? src.machines.find((m) => m.id === id)?.name ?? null : null);
  const onLine = (machineId: string | null, lineId?: string | null) => (lineId != null && lineId === src.lineId) || (machineId != null && mine.has(machineId));
  const out: WorkItem[] = [];
  for (const i of src.incidents ?? []) {
    if (!onLine(i.machine_id, i.line_id)) continue;
    const open = i.status === "open" || i.status === "monitoring";
    out.push({ key: `stop-${i.id}`, kind: "stop", title: i.title, detail: [i.severity_label, i.fault_code].filter(Boolean).join(" · ") || null,
      machineId: i.machine_id, machineName: i.machine_name ?? name(i.machine_id), at: i.started_at, open, ownerId: i.owner_id,
      href: `/incidents/${enc(i.id)}`, rank: open ? 0 : 5 });
  }
  for (const w of src.workOrders ?? []) {
    if (!w.machine_id || !mine.has(w.machine_id)) continue;
    const open = w.closed_at == null;
    out.push({ key: `wo-${w.id}`, kind: "work_order", title: w.description ?? `Work order ${w.external_id}`,
      detail: [w.external_id, w.is_failure ? "failure" : w.type, w.downtime_minutes ? `${minutesText(w.downtime_minutes)} down` : null].filter(Boolean).join(" · "),
      machineId: w.machine_id, machineName: name(w.machine_id), at: w.opened_at, open, ownerId: null,
      href: `/machines/${enc(w.machine_id)}/work-orders`, rank: open ? 2 : 6 });
  }
  for (const t of src.pms ?? []) {
    if (t.status !== "active" || !mine.has(t.machine_id)) continue;
    const due = pmDue(t, src.today);
    const text = DUE_TEXT[due.state];
    if (!text) continue;                                     // later, by hours or no interval: not work for now
    out.push({ key: `pm-${t.id}`, kind: "pm", title: t.title, detail: text(due.daysLate, due.dueOn),
      machineId: t.machine_id, machineName: t.machine_name ?? name(t.machine_id), at: due.dueOn, open: true, ownerId: null,
      href: `/machines/${enc(t.machine_id)}/pm?view=tasks`, rank: due.state === "overdue" || due.state === "today" ? 1 : 3 });
  }
  for (const a of src.actions ?? []) {
    if (!a.machine_id || !mine.has(a.machine_id)) continue;
    if (a.status !== "open") continue;
    const open = true;
    const late = a.due_on ? Math.round((utc(src.today) - utc(a.due_on)) / DAY) : null;
    out.push({ key: `act-${a.id}`, kind: "action", title: a.title, detail: a.due_on ? (late! > 0 ? `Overdue ${late} day${late === 1 ? "" : "s"}` : `Due ${a.due_on}`) : `From ${a.incident_title}`,
      machineId: a.machine_id, machineName: name(a.machine_id), at: a.due_on ?? a.created_at, open, ownerId: a.owner_id,
      href: a.incident_href, rank: late != null && late > 0 ? 1 : 3 });
  }
  return out.sort((a, b) => a.rank - b.rank || (b.at ?? "").localeCompare(a.at ?? "") || a.title.localeCompare(b.title));
}

function utc(d: Date | string): number {
  const x = new Date(d);
  return Date.UTC(x.getUTCFullYear(), x.getUTCMonth(), x.getUTCDate());
}

export interface WorkFilter { open: boolean; mine: boolean; thisWeek: boolean; machineId: string | null }
export const DEFAULT_WORK_FILTER: WorkFilter = { open: true, mine: false, thisWeek: false, machineId: null };

/** This week = the last 7 days up to today, plus anything due in the next 7 (a PM due Friday is this week's work). */
export function inThisWeek(at: string | null, today: Date | string): boolean {
  if (!at) return false;
  const t = Date.parse(at.length === 10 ? `${at}T00:00:00Z` : at);
  if (Number.isNaN(t)) return false;
  const d = (t - utc(today)) / DAY;
  return d >= -6 && d < 8;
}

export function filterWork(items: WorkItem[], f: WorkFilter, me: string | null, today: Date | string): WorkItem[] {
  return items.filter((i) =>
    (!f.open || i.open)
    && (!f.mine || (me != null && i.ownerId === me))
    && (!f.thisWeek || inThisWeek(i.at, today))
    && (!f.machineId || i.machineId === f.machineId));
}

/** Counts shown on the chips, each with the other chips applied (so the number is what you get by tapping it). */
export function chipCounts(items: WorkItem[], f: WorkFilter, me: string | null, today: Date | string): Record<"open" | "mine" | "thisWeek", number> {
  return {
    open: filterWork(items, { ...f, open: true }, me, today).length,
    mine: filterWork(items, { ...f, mine: true }, me, today).length,
    thisWeek: filterWork(items, { ...f, thisWeek: true }, me, today).length,
  };
}

/** "3 open: 1 stop, 1 PM due, 1 work order." */
export function workAnswer(items: WorkItem[]): string {
  const open = items.filter((i) => i.open);
  if (!open.length) return "Nothing open on this line.";
  const by = (k: WorkItem["kind"], one: string, many: string) => { const n = open.filter((i) => i.kind === k).length; return n ? `${n} ${n === 1 ? one : many}` : null; };
  const parts = [by("stop", "stop", "stops"), by("pm", "PM due", "PMs due"), by("work_order", "work order", "work orders"), by("action", "follow-up action", "follow-up actions")].filter(Boolean);
  return `${open.length} open: ${parts.join(", ")}.`;
}
