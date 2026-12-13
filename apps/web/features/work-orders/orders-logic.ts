/** Pure helpers for the planner's list, board and "My work" (unit-tested in orders-logic.test.ts). */
import {
  NO_FILTERS, PRIORITIES, STATUSES, UNASSIGNED,
  type Activity, type Filters, type Order, type OrderSource, type OrderStatus, type Person, type Priority, type SavedView,
} from "./orders-types";

export const STATUS_LABEL: Record<OrderStatus, string> = {
  open: "Open", assigned: "Assigned", in_progress: "In progress", waiting_parts: "Waiting for parts", done: "Done",
};
export const PRIORITY_LABEL: Record<Priority, string> = { urgent: "Urgent", high: "High", normal: "Normal", low: "Low" };
const PRIORITY_RANK: Record<Priority, number> = { urgent: 0, high: 1, normal: 2, low: 3 };

/** Local calendar day as YYYY-MM-DD. */
export function dayOf(d: Date): string {
  const p = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`;
}

export const isDone = (o: Pick<Order, "status">) => o.status === "done";

/** Overdue = not done and due before today. */
export function isOverdue(o: Pick<Order, "status" | "due_on">, today: string): boolean {
  return !isDone(o) && !!o.due_on && o.due_on < today;
}

export function isDueToday(o: Pick<Order, "status" | "due_on">, today: string): boolean {
  return !isDone(o) && o.due_on === today;
}

export type Dim = "line" | "machine" | "status" | "assignee" | "priority";

function value(o: Order, dim: Dim): string {
  switch (dim) {
    case "line": return o.line_id ?? "";
    case "machine": return o.machine_id ?? "";
    case "status": return o.status;
    case "priority": return o.priority;
    case "assignee": return o.assignee?.id ?? UNASSIGNED;
  }
}

export function matches(o: Order, f: Filters, today: string, skip?: Dim | "overdue"): boolean {
  for (const dim of ["line", "machine", "status", "assignee", "priority"] as Dim[]) {
    if (dim !== skip && f[dim] && value(o, dim) !== f[dim]) return false;
  }
  return skip === "overdue" || !f.overdue || isOverdue(o, today);
}

export function applyFilters(orders: Order[], f: Filters, today: string): Order[] {
  return orders.filter((o) => matches(o, f, today));
}

/** Count per option of one filter, with every OTHER filter applied (so the numbers are what you would get by picking it). */
export function facetCounts(orders: Order[], f: Filters, dim: Dim, today: string): Map<string, number> {
  const out = new Map<string, number>();
  for (const o of orders) if (matches(o, f, today, dim)) out.set(value(o, dim), (out.get(value(o, dim)) ?? 0) + 1);
  return out;
}

export function overdueCount(orders: Order[], f: Filters, today: string): number {
  return orders.filter((o) => matches(o, f, today, "overdue") && isOverdue(o, today)).length;
}

export function activeFilterCount(f: Filters): number {
  return (["line", "machine", "status", "assignee", "priority"] as Dim[]).filter((d) => f[d]).length + (f.overdue ? 1 : 0);
}

export function sameFilters(a: Filters, b: Filters): boolean {
  return (Object.keys(NO_FILTERS) as (keyof Filters)[]).every((k) => a[k] === b[k]);
}

/** Overdue first, then by due date, then priority, then newest; done last. */
export function sortOrders(orders: Order[], today: string): Order[] {
  const key = (o: Order) => [isDone(o) ? 1 : 0, isOverdue(o, today) ? 0 : 1, o.due_on ?? "9999-99-99", PRIORITY_RANK[o.priority]] as const;
  return [...orders].sort((a, b) => {
    const ka = key(a), kb = key(b);
    for (let i = 0; i < ka.length; i++) if (ka[i] !== kb[i]) return ka[i] < kb[i] ? -1 : 1;
    return b.created_at.localeCompare(a.created_at) || a.number.localeCompare(b.number);
  });
}

export function byStatus(orders: Order[], today: string): Record<OrderStatus, Order[]> {
  const out = Object.fromEntries(STATUSES.map((s) => [s, [] as Order[]])) as Record<OrderStatus, Order[]>;
  for (const o of sortOrders(orders, today)) out[o.status].push(o);
  return out;
}

/** "My work": open orders assigned to me, overdue then due today first, then the rest by due date. */
export function myWork(orders: Order[], meId: string, today: string): { order: Order; when: "overdue" | "today" | "later" | "none" }[] {
  const mine = orders.filter((o) => o.assignee?.id === meId && !isDone(o));
  const when = (o: Order) => (isOverdue(o, today) ? "overdue" : isDueToday(o, today) ? "today" : o.due_on ? "later" : "none") as "overdue" | "today" | "later" | "none";
  const rank = { overdue: 0, today: 1, later: 2, none: 3 } as const;
  return sortOrders(mine, today).map((order) => ({ order, when: when(order) }))
    .sort((a, b) => rank[a.when] - rank[b.when] || PRIORITY_RANK[a.order.priority] - PRIORITY_RANK[b.order.priority]);
}

/* ---------- changes (each one records who and when) ---------- */

export type Change =
  | { kind: "assign"; to: Person | null }
  | { kind: "status"; to: OrderStatus }
  | { kind: "due"; to: string | null }
  | { kind: "priority"; to: Priority }
  | { kind: "note"; text: string };

export function describe(c: Change, o: Pick<Order, "status">): string {
  switch (c.kind) {
    case "assign": return c.to ? `Assigned to ${c.to.name}` : "Unassigned";
    case "status": return `Status: ${STATUS_LABEL[o.status]} → ${STATUS_LABEL[c.to]}`;
    case "due": return c.to ? `Due date set to ${c.to}` : "Due date cleared";
    case "priority": return `Priority set to ${PRIORITY_LABEL[c.to]}`;
    case "note": return "Note";
  }
}

/** Apply one change, returning a new order. Assigning an open order makes it "Assigned"; clearing the person of an
 *  "Assigned" order makes it "Open" again. Other statuses are left to the person. */
export function applyChange(o: Order, c: Change, by: Person, at: string, id: string): Order {
  const entry: Activity = { id, at, by, text: describe(c, o), note: c.kind === "note" ? c.text.trim() : null };
  let next: Order = { ...o, updated_at: at };
  if (c.kind === "assign") {
    next.assignee = c.to;
    if (c.to && o.status === "open") next.status = "assigned";
    if (!c.to && o.status === "assigned") next.status = "open";
    if (next.status !== o.status) entry.text += ` (${STATUS_LABEL[o.status]} → ${STATUS_LABEL[next.status]})`;
  }
  if (c.kind === "status") next.status = c.to;
  if (c.kind === "due") next.due_on = c.to;
  if (c.kind === "priority") next.priority = c.to;
  if (c.kind === "note" && !c.text.trim()) return o;
  next = { ...next, activity: [...o.activity, entry] };
  return next;
}

/** Bulk: the same change on every selected id. Orders that would not change are left untouched (no empty history). */
export function applyBulk(orders: Order[], ids: Set<string>, c: Change, by: Person, at: string, newId: () => string): Order[] {
  return orders.map((o) => {
    if (!ids.has(o.id)) return o;
    if (c.kind === "assign" && (o.assignee?.id ?? null) === (c.to?.id ?? null)) return o;
    if (c.kind === "status" && o.status === c.to) return o;
    if (c.kind === "due" && o.due_on === c.to) return o;
    if (c.kind === "priority" && o.priority === c.to) return o;
    return applyChange(o, c, by, at, newId());
  });
}

/* ---------- create from where the problem is ---------- */

export interface Prefill {
  machine_id: string | null;
  source: OrderSource;
  fault_code: string | null;
  stop_minutes: number | null;
  cause: string | null;
  cause_source: string | null;
  title: string;
}

const clean = (s: string | null | undefined, max = 200) => { const t = (s ?? "").replace(/\s+/g, " ").trim(); return t ? t.slice(0, max) : null; };

/** Read a prefill from the link's query string. The link is built by the stop, fault or machine page. Nothing here
 *  invents a cause: it only carries one that was cited on the source (`cause` + `cause_source`). */
export function prefillFromQuery(q: URLSearchParams, machineName: (id: string) => string | null = () => null): Prefill {
  const kind = (["stop", "fault", "machine"] as const).find((k) => k === q.get("from")) ?? (q.get("stop") ? "stop" : q.get("fault") ? "fault" : q.get("machine") ? "machine" : "manual");
  const machine = clean(q.get("machine"), 80);
  const fault = clean(q.get("fault"), 40);
  const stopId = clean(q.get("stop"), 80);
  const minutes = Number(q.get("minutes"));
  const cause = clean(q.get("cause"), 300);
  const causeSource = cause ? clean(q.get("cause_source"), 200) : null;
  const name = machine ? machineName(machine) : null;
  const id = kind === "stop" ? stopId : kind === "fault" ? fault : machine;
  const href = clean(q.get("back"), 200);
  const label = kind === "stop" ? `Stop${name ? ` on ${name}` : ""}${fault ? ` · ${fault}` : ""}`
    : kind === "fault" ? `Fault ${fault ?? ""}${name ? ` on ${name}` : ""}`.trim()
    : kind === "machine" ? name ?? "Machine" : "Created here";
  const safeHref = href && href.startsWith("/") && !href.startsWith("//") ? href : null;
  const title = clean(q.get("title"))
    ?? (kind === "fault" || (kind === "stop" && fault) ? `${fault ? `Fault ${fault}` : "Stop"}${name ? ` on ${name}` : ""}` : name ? `Work on ${name}` : "");
  return {
    machine_id: machine, source: { kind, id, label, href: safeHref }, fault_code: fault,
    stop_minutes: Number.isFinite(minutes) && minutes > 0 ? Math.round(minutes) : null, cause, cause_source: causeSource, title,
  };
}

/** The href that a stop, fault or machine page uses for its "Create work order" action. */
export function createHref(p: { from: "stop" | "fault" | "machine"; machine?: string | null; stop?: string | null; fault?: string | null;
  minutes?: number | null; cause?: string | null; causeSource?: string | null; back?: string | null }): string {
  const q = new URLSearchParams({ from: p.from });
  if (p.machine) q.set("machine", p.machine);
  if (p.stop) q.set("stop", p.stop);
  if (p.fault) q.set("fault", p.fault);
  if (p.minutes) q.set("minutes", String(Math.round(p.minutes)));
  if (p.cause) { q.set("cause", p.cause); if (p.causeSource) q.set("cause_source", p.causeSource); }
  if (p.back) q.set("back", p.back);
  return `/work-orders/new?${q.toString()}`;
}

/** Orders made from one stop, fault or machine page (the back-link: the stop shows its order). */
export function ordersForSource(orders: Order[], kind: OrderSource["kind"], id: string): Order[] {
  return orders.filter((o) => o.source.kind === kind && o.source.id === id);
}

/* ---------- saved views ---------- */

export function addView(views: SavedView[], name: string, filters: Filters, id: string): SavedView[] {
  const n = name.trim().slice(0, 60);
  if (!n) return views;
  const rest = views.filter((v) => v.name.toLowerCase() !== n.toLowerCase());
  return [...rest, { id, name: n, filters: { ...filters } }];
}

/** Sanitise saved JSON from storage. Anything unexpected is dropped. */
export function readViews(raw: unknown): SavedView[] {
  if (!Array.isArray(raw)) return [];
  const out: SavedView[] = [];
  for (const v of raw) {
    if (!v || typeof v !== "object" || typeof v.id !== "string" || typeof v.name !== "string") continue;
    out.push({ id: v.id, name: v.name.slice(0, 60), filters: readFilters(v.filters) });
  }
  return out;
}

export function readFilters(raw: unknown): Filters {
  const r = (raw && typeof raw === "object" ? raw : {}) as Record<string, unknown>;
  const s = (k: keyof Filters) => (typeof r[k] === "string" ? (r[k] as string) : "");
  const status = s("status"), priority = s("priority");
  return {
    line: s("line"), machine: s("machine"), assignee: s("assignee"),
    status: (STATUSES as readonly string[]).includes(status) ? status : "",
    priority: (PRIORITIES as readonly string[]).includes(priority) ? priority : "",
    overdue: r.overdue === true,
  };
}

/* ---------- export (the hand-off to the plant's CMMS) ---------- */

const COLS: [string, (o: Order) => unknown][] = [
  ["number", (o) => o.number], ["title", (o) => o.title], ["machine", (o) => o.machine_name], ["line", (o) => o.line_name],
  ["status", (o) => STATUS_LABEL[o.status]], ["priority", (o) => PRIORITY_LABEL[o.priority]], ["assignee", (o) => o.assignee?.name],
  ["due", (o) => o.due_on], ["created", (o) => o.created_at], ["created_by", (o) => o.created_by.name],
  ["fault_code", (o) => o.fault_code], ["stop_minutes", (o) => o.stop_minutes], ["cause", (o) => o.cause], ["cause_source", (o) => o.cause_source],
  ["from", (o) => o.source.label], ["last_change", (o) => o.activity.length ? `${o.activity[o.activity.length - 1].text} by ${o.activity[o.activity.length - 1].by.name} at ${o.activity[o.activity.length - 1].at}` : ""],
];

function cell(v: unknown): string {
  let s = v == null ? "" : String(v);
  if (/^[=+\-@\t\r]/.test(s)) s = "'" + s; // spreadsheet formula injection
  return /[",\n\r]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
}

export function ordersToCsv(orders: Order[]): string {
  const rows = [COLS.map(([h]) => h).join(",")];
  for (const o of orders) rows.push(COLS.map(([, f]) => cell(f(o))).join(","));
  return rows.join("\r\n") + "\r\n";
}

export function nextNumber(orders: Pick<Order, "number">[]): string {
  const max = orders.reduce((m, o) => Math.max(m, Number(/(\d+)$/.exec(o.number)?.[1] ?? 0)), 0);
  return `RL-${String(max + 1).padStart(4, "0")}`;
}

export function whenText(iso: string): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  const p = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`;
}
