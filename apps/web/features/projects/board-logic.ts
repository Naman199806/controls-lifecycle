/** Pure helpers for the project board (brief 201): joining items with tickets, filters, grouping, sort, WIP, progress,
 *  timeline positions and the status-post roll-up. No fetches, no React, no invented numbers: sums are sums of what
 *  people typed. Unit-tested in board-logic.test.ts. Read-only toward the plant. */
import { KIND_LABEL as TICKET_KIND_LABEL, isClosed, STATUS_LABEL as TICKET_STATUS_LABEL } from "../tickets/logic";
import type { Ticket } from "../tickets/types";
import {
  type BoardBy, type BoardConfig, type FieldDef, type GroupBy, type Health, type Item, type ItemFilters, type MilestoneLite,
  type Priority, type Row, type Scale, type SortKey, type StatusDef, type StatusPost, type Window,
} from "./board-types";

export const HEALTH_LABEL: Record<Health, string> = { on_track: "On track", at_risk: "At risk", off_track: "Off track" };
export const HEALTH_TONE: Record<Health, "success" | "accent" | "danger"> = { on_track: "success", at_risk: "accent", off_track: "danger" };
export const PRIORITY_RANK: Record<Priority, number> = { urgent: 0, high: 1, normal: 2, low: 3 };
export const UNSET_KEY = "__none";

/* ---------- dates (plain YYYY-MM-DD, UTC arithmetic: no time zones to get wrong) ---------- */

const DAY = 86_400_000;
export const toMs = (d: string): number => Date.parse(`${d}T00:00:00Z`);
export const fromMs = (ms: number): string => new Date(ms).toISOString().slice(0, 10);
export const addDays = (d: string, n: number): string => fromMs(toMs(d) + n * DAY);
export const diffDays = (a: string, b: string): number => Math.round((toMs(b) - toMs(a)) / DAY);
/** Monday of the week the day falls in. */
export function weekStart(d: string): string { const wd = (new Date(toMs(d)).getUTCDay() + 6) % 7; return addDays(d, -wd); }
export const monthStart = (d: string): string => `${d.slice(0, 7)}-01`;

/* ---------- the board's own defaults ---------- */

export const DEFAULT_STATUSES: StatusDef[] = [
  { key: "todo", label: "To do", wip: null, done: false },
  { key: "doing", label: "Doing", wip: null, done: false },
  { key: "done", label: "Done", wip: null, done: true },
];
export const defaultBoard = (): BoardConfig => ({ statuses: DEFAULT_STATUSES.map((s) => ({ ...s })), fields: [], template: "blank", scope: "line", line_ids: [], windows: [] });

export const statusLabel = (b: Pick<BoardConfig, "statuses">, key: string): string => b.statuses.find((s) => s.key === key)?.label ?? key;
export const isDoneStatus = (b: Pick<BoardConfig, "statuses">, key: string): boolean => !!b.statuses.find((s) => s.key === key)?.done;

/** Status keys are made from the label: lower case, words joined with "_". A taken key gets a number. */
export function statusKey(label: string, taken: string[]): string {
  const base = label.trim().toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_|_$/g, "") || "status";
  let key = base, n = 2;
  while (taken.includes(key)) key = `${base}_${n++}`;
  return key;
}

/** Why a board config cannot be saved, or null. The server checks again. */
export function boardProblem(b: BoardConfig): string | null {
  if (b.statuses.length < 1 || b.statuses.length > 12) return "A board needs 1 to 12 statuses.";
  if (new Set(b.statuses.map((s) => s.key)).size !== b.statuses.length) return "Two statuses have the same key.";
  if (b.statuses.some((s) => !s.label.trim())) return "Every status needs a name.";
  if (b.statuses.some((s) => s.wip != null && (!Number.isInteger(s.wip) || s.wip < 1))) return "A WIP limit is a whole number of 1 or more, or empty.";
  if (!b.statuses.some((s) => s.done)) return "Mark one status as the finished one.";
  if (b.fields.length > 20) return "At most 20 custom fields.";
  if (b.fields.some((f) => !f.name.trim())) return "Every field needs a name.";
  if (b.fields.some((f) => f.type === "select" && f.options.length === 0)) return "A single-select field needs options.";
  return null;
}

/* ---------- items joined with tickets ---------- */

/** What a card, a row or a bar shows: the ticket's fields read live, the item's own planning fields on top. */
export function toRow(item: Item, ticket: Ticket | null | undefined, board: Pick<BoardConfig, "statuses">): Row {
  const t = ticket ?? null;
  return {
    id: item.id, item, ticket_id: item.ticket_id,
    number: t ? t.number : null,
    title: t ? t.title : item.title,
    owner: t ? t.owner.name : item.owner_name,
    assignee: t ? (t.assignees[0]?.name ?? null) : item.assignee_name,
    owner_id: t ? t.owner.id : null,
    assignee_ids: t ? t.assignees.map((a) => a.id) : [],
    team: t ? t.team : item.team,
    kind: t ? t.kind : item.kind,
    priority: t ? t.priority : item.priority,
    line_id: t ? t.line_id : item.line_id,
    machine_id: t ? t.machine_id : item.machine_id,
    machine_name: t ? t.machine_name : null,
    start_on: item.start_on,
    due_on: item.due_on ?? (t ? t.due_on : null),
    status: item.status,
    done: isDoneStatus(board, item.status),
    comments: t ? t.activity.filter((a) => a.type === "comment" && !a.struck_at).length : 0,
    attachments: t ? t.attachments.length : 0,
    estimate_h: item.estimate_h, cost: item.cost, custom: item.custom, milestone_id: item.milestone_id,
    ticket_status: t ? (isClosed(t) ? `${TICKET_STATUS_LABEL[t.status]}` : TICKET_STATUS_LABEL[t.status]) : null,
  };
}

export function toRows(items: Item[], tickets: Ticket[], board: Pick<BoardConfig, "statuses">): Row[] {
  const byId = new Map(tickets.map((t) => [t.id, t]));
  return items.map((i) => toRow(i, i.ticket_id ? byId.get(i.ticket_id) : null, board));
}

export const kindLabel = (kind: string): string => (TICKET_KIND_LABEL as Record<string, string>)[kind] ?? (kind === "task" ? "Task" : kind);

/* ---------- filters (the same ones as the ticket list) ---------- */

export const isOverdueRow = (r: Pick<Row, "done" | "due_on">, today: string): boolean => !r.done && !!r.due_on && r.due_on < today;

export function matchesRow(r: Row, f: ItemFilters, today: string, me: { id: string; name: string }): boolean {
  if (f.status && r.status !== f.status) return false;
  if (f.kind && r.kind !== f.kind) return false;
  if (f.owner && (r.owner_id ?? r.owner) !== f.owner && r.owner !== f.owner) return false;
  if (f.assignee && !r.assignee_ids.includes(f.assignee) && r.assignee !== f.assignee) return false;
  if (f.team && r.team !== f.team) return false;
  if (f.priority && r.priority !== f.priority) return false;
  if (f.line && r.line_id !== f.line) return false;
  if (f.machine && r.machine_id !== f.machine) return false;
  if (f.q.trim()) {
    const hay = [r.number, r.title, r.owner, r.assignee, r.machine_name, r.team].join(" ").toLowerCase();
    const n = /^#?(\d{4,})$/.exec(f.q.trim());
    if (n) { if (!(r.number ?? "").endsWith(n[1])) return false; }
    else if (!f.q.toLowerCase().split(/\s+/).filter(Boolean).every((w) => hay.includes(w))) return false;
  }
  if (f.mine && !(r.owner_id === me.id || r.assignee_ids.includes(me.id) || r.owner === me.name || r.assignee === me.name)) return false;
  return !f.overdue || isOverdueRow(r, today);
}
export const filterRows = (rows: Row[], f: ItemFilters, today: string, me: { id: string; name: string }): Row[] => rows.filter((r) => matchesRow(r, f, today, me));
export const filterCount = (f: ItemFilters): number => Object.values(f).filter((v) => v !== "" && v !== false).length;

/* ---------- sort and group ---------- */

export function sortRows(rows: Row[], by: SortKey, board: Pick<BoardConfig, "statuses">): Row[] {
  const order = new Map(board.statuses.map((s, i) => [s.key, i]));
  const date = (d: string | null) => d ?? "9999-99-99";
  const cmp: Record<SortKey, (a: Row, b: Row) => number> = {
    manual: (a, b) => a.item.position - b.item.position,
    due: (a, b) => date(a.due_on).localeCompare(date(b.due_on)),
    start: (a, b) => date(a.start_on).localeCompare(date(b.start_on)),
    title: (a, b) => a.title.localeCompare(b.title),
    priority: (a, b) => PRIORITY_RANK[a.priority] - PRIORITY_RANK[b.priority],
    status: (a, b) => (order.get(a.status) ?? 99) - (order.get(b.status) ?? 99),
  };
  return [...rows].sort((a, b) => cmp[by](a, b) || a.item.position - b.item.position || a.id.localeCompare(b.id));
}

export interface Group { key: string; label: string; rows: Row[]; wip: number | null; over: boolean }

function keyOf(r: Row, by: GroupBy | BoardBy): string {
  switch (by) {
    case "status": return r.status;
    case "owner": return r.owner ?? UNSET_KEY;
    case "assignee": return r.assignee ?? UNSET_KEY;
    case "team": return r.team || UNSET_KEY;
    case "kind": return r.kind;
    case "priority": return r.priority;
    case "machine": return r.machine_name ?? UNSET_KEY;
    default: return "";
  }
}
function labelOf(key: string, by: GroupBy | BoardBy, board: Pick<BoardConfig, "statuses">): string {
  if (key === UNSET_KEY) return by === "owner" ? "No owner" : by === "assignee" ? "Unassigned" : by === "team" ? "No team" : by === "machine" ? "No machine" : "None";
  if (by === "status") return statusLabel(board, key);
  if (by === "kind") return kindLabel(key);
  if (by === "priority") return key.charAt(0).toUpperCase() + key.slice(1);
  return key;
}

/** Columns or groups. Status columns come in the board's own order and always exist (an empty column is a drop target);
 *  other groupings list what is there, named values first and "none" last. WIP is counted on status columns only. */
export function groupRows(rows: Row[], by: GroupBy | BoardBy, board: Pick<BoardConfig, "statuses">): Group[] {
  if (!by) return [{ key: "", label: "", rows, wip: null, over: false }];
  if (by === "status") {
    return board.statuses.map((s) => {
      const inCol = rows.filter((r) => r.status === s.key);
      return { key: s.key, label: s.label, rows: inCol, wip: s.wip, over: s.wip != null && inCol.length > s.wip };
    });
  }
  const map = new Map<string, Row[]>();
  for (const r of rows) { const k = keyOf(r, by); (map.get(k) ?? map.set(k, []).get(k)!).push(r); }
  const keys = [...map.keys()].sort((a, b) => (a === UNSET_KEY ? 1 : b === UNSET_KEY ? -1 : labelOf(a, by, board).localeCompare(labelOf(b, by, board))));
  return keys.map((k) => ({ key: k, label: labelOf(k, by, board), rows: map.get(k)!, wip: null, over: false }));
}

/** A column over its WIP limit is flagged in words; moving a card there is allowed (a limit is a signal, not a lock). */
export function wipText(g: Pick<Group, "rows" | "wip" | "over">): string {
  if (g.wip == null) return `${g.rows.length}`;
  return g.over ? `${g.rows.length} of ${g.wip}, over the limit` : `${g.rows.length} of ${g.wip}`;
}

/* ---------- moving cards ---------- */

/** The item list after dragging `id` to `status`, ahead of `beforeId` (or last). Positions mirror the server: the
 *  midpoint between neighbours, so one row changes. Returns the same list when nothing moved. */
export function moveItem(items: Item[], id: string, status: string, beforeId: string | null = null): Item[] {
  const cur = items.find((i) => i.id === id);
  if (!cur || id === beforeId) return items;
  const col = items.filter((i) => i.status === status && i.id !== id).sort((a, b) => a.position - b.position);
  let pos: number;
  if (beforeId) {
    const at = col.findIndex((i) => i.id === beforeId);
    if (at < 0) return items;
    pos = at === 0 ? col[0].position - 1 : (col[at - 1].position + col[at].position) / 2;
  } else pos = (col.length ? col[col.length - 1].position : 0) + 1;
  if (cur.status === status && cur.position === pos) return items;
  return items.map((i) => (i.id === id ? { ...i, status, position: pos } : i));
}

/* ---------- progress, totals, risk ---------- */

export interface Progress { total: number; done: number; open: number; overdue: number; pct: number }
export function progress(rows: Row[], today: string): Progress {
  const done = rows.filter((r) => r.done).length;
  return { total: rows.length, done, open: rows.length - done, overdue: rows.filter((r) => isOverdueRow(r, today)).length,
    pct: rows.length ? Math.round((done / rows.length) * 100) : 0 };
}
export function progressText(p: Progress): string {
  if (p.total === 0) return "No items yet";
  return `${p.done} of ${p.total} done${p.overdue ? `, ${p.overdue} overdue` : ""}`;
}

export interface Sums { estimate_h: number; cost: number }
export const sums = (rows: Row[]): Sums => ({
  estimate_h: Math.round(rows.reduce((a, r) => a + (r.estimate_h ?? 0), 0) * 100) / 100,
  cost: Math.round(rows.reduce((a, r) => a + (r.cost ?? 0), 0) * 100) / 100,
});

export function nextMilestone(ms: MilestoneLite[], today: string): MilestoneLite | null {
  return [...ms].filter((m) => !m.done_on && m.due_date >= today).sort((a, b) => a.due_date.localeCompare(b.due_date))[0] ?? null;
}
export const latestPost = (posts: StatusPost[]): StatusPost | null =>
  [...posts].sort((a, b) => b.created_at.localeCompare(a.created_at))[0] ?? null;

/** At risk: the owner said so (latest post), or the numbers say so: an overdue open item or milestone. */
export function riskReasons(opts: { posts: StatusPost[]; progress: Progress; milestones: MilestoneLite[]; today: string; open: boolean }): string[] {
  if (!opts.open) return [];
  const out: string[] = [];
  const last = latestPost(opts.posts);
  if (last && last.health !== "on_track") out.push(`Owner says ${HEALTH_LABEL[last.health].toLowerCase()}`);
  if (opts.progress.overdue) out.push(`${opts.progress.overdue} overdue item${opts.progress.overdue === 1 ? "" : "s"}`);
  const late = opts.milestones.filter((m) => !m.done_on && m.due_date < opts.today).length;
  if (late) out.push(`${late} milestone${late === 1 ? "" : "s"} past due`);
  return out;
}

/* ---------- custom fields ---------- */

/** Text typed in a custom field -> the stored value, or undefined when it is not valid for the field. */
export function parseCustom(f: FieldDef, text: string): string | number | null | undefined {
  const t = text.trim();
  if (t === "") return null;
  if (f.type === "number" || f.type === "cost") { const n = Number(t.replace(/[$,\s]/g, "")); return Number.isFinite(n) && n >= 0 ? n : undefined; }
  if (f.type === "date") return /^\d{4}-\d{2}-\d{2}$/.test(t) && !Number.isNaN(toMs(t)) ? t : undefined;
  if (f.type === "select") return f.options.includes(t) ? t : undefined;
  return t.slice(0, 300);
}
export const customText = (v: string | number | null | undefined): string => (v == null ? "" : String(v));

/* ---------- timeline ---------- */

export interface Tick { at: number; label: string }
export interface Bar { id: string; left: number; width: number; done: boolean; overdue: boolean }
export interface Marker { id: string; at: number; title: string; done: boolean; overdue: boolean }
export interface Shade { left: number; width: number; label: string }
export interface TimelineLayout {
  lo: string; hi: string; days: number; ticks: Tick[]; bars: Bar[]; markers: Marker[]; today: number | null; windows: Shade[]; unscheduled: Row[];
}

/** Items with a start and/or due date become bars on one axis; milestones are markers; windows are shaded; "today" is a
 *  line when it falls inside. Items with no date at all are listed as unscheduled. An item with one date is a one-day bar. */
export function timelineLayout(rows: Row[], milestones: MilestoneLite[], windows: Window[], scale: Scale, today: string): TimelineLayout {
  const dated = rows.filter((r) => r.start_on || r.due_on);
  const unscheduled = rows.filter((r) => !r.start_on && !r.due_on);
  const dates = [today, ...dated.flatMap((r) => [r.start_on, r.due_on].filter((x): x is string => !!x)), ...milestones.map((m) => m.due_date),
    ...windows.flatMap((w) => [w.start, w.end])];
  let lo = dates.reduce((a, b) => (a < b ? a : b)), hi = dates.reduce((a, b) => (a > b ? a : b));
  if (scale === "week") { lo = weekStart(lo); hi = addDays(weekStart(hi), 7); } else { lo = monthStart(lo); const nm = new Date(toMs(monthStart(hi))); nm.setUTCMonth(nm.getUTCMonth() + 1); hi = fromMs(nm.getTime()); }
  const days = Math.max(1, diffDays(lo, hi));
  const pos = (d: string) => (diffDays(lo, d) / days) * 100;
  const ticks: Tick[] = [];
  if (scale === "week") for (let d = lo; d < hi; d = addDays(d, 7)) ticks.push({ at: pos(d), label: d.slice(5) });
  else for (let d = lo; d < hi; d = (() => { const x = new Date(toMs(d)); x.setUTCMonth(x.getUTCMonth() + 1); return fromMs(x.getTime()); })()) ticks.push({ at: pos(d), label: d.slice(0, 7) });
  const bars: Bar[] = dated.map((r) => {
    const s = r.start_on ?? r.due_on!, e = r.due_on ?? r.start_on!;
    const a = s < e ? s : e, b = s < e ? e : s;
    return { id: r.id, left: pos(a), width: Math.max(0.8, ((diffDays(a, b) + 1) / days) * 100), done: r.done, overdue: isOverdueRow(r, today) };
  });
  const markers: Marker[] = milestones.map((m) => ({ id: m.id, at: pos(m.due_date), title: m.title, done: !!m.done_on, overdue: !m.done_on && m.due_date < today }));
  const shades: Shade[] = windows.map((w) => ({ left: pos(w.start), width: ((diffDays(w.start, w.end) + 1) / days) * 100, label: w.label }));
  const t = pos(today);
  return { lo, hi, days, ticks, bars, markers, today: t >= 0 && t <= 100 ? t : null, windows: shades, unscheduled };
}

/** Dragging a bar by `deltaDays` moves both dates (an item with one date moves that one). Keeps start <= due. */
export function shiftDates(r: Pick<Row, "start_on" | "due_on">, deltaDays: number): { start_on: string | null; due_on: string | null } {
  return { start_on: r.start_on ? addDays(r.start_on, deltaDays) : null, due_on: r.due_on ? addDays(r.due_on, deltaDays) : null };
}
/** Pixels dragged -> whole days, for a track `trackPx` wide that spans `days`. */
export const dragDays = (dxPx: number, trackPx: number, days: number): number => (trackPx <= 0 ? 0 : Math.round((dxPx / trackPx) * days));

/* ---------- adding items ---------- */

export type AddInput = { kind: "ticket"; query: string } | { kind: "draft"; title: string } | { kind: "none" };
/** "Order servo" is a draft; "#1042" or "# crane" asks for the ticket picker. */
export function parseAdd(text: string): AddInput {
  const t = text.trim();
  if (!t) return { kind: "none" };
  if (t.startsWith("#")) return { kind: "ticket", query: t.slice(1).trim() };
  return { kind: "draft", title: t.slice(0, 200) };
}
