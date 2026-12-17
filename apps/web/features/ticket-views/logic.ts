/**
 * Tickets you can run a shift on (brief 237): saved views, SLA state, keyboard and mentions. Pure rules, unit-tested in
 * logic.test.ts. A view only narrows what the viewer may already open (`canSee`): it can never widen it.
 * SLA timers are brief 227's (store.department_work.existing_due): the ticket's due date, else its kind's span.
 */
import { applyFilters, canSee, dayOf, isClosed, isComment, readFilters, sameFilters } from "../tickets/logic";
import { NO_FILTERS, type Filters, type SortKey, type Ticket, type TicketKind, type Viewer } from "../tickets/types";

/* ---------- SLA ---------- */

/** The same hours as the server's EXISTING_KIND_SLA_HOURS (227). */
export const SLA_HOURS: Record<TicketKind, number> = { work_order: 72, quality_hold: 24, rework: 72, controls_check: 72, follow_up: 168, improvement: 336 };
export type SlaState = "on_time" | "due_soon" | "late";
export const SLA_LABEL: Record<SlaState, string> = { on_time: "On time", due_soon: "Due soon", late: "Late" };
const HOUR = 3_600_000;

/** When a ticket is due. `override` is a department request's own timer, kept by the server. */
export function dueAt(t: Pick<Ticket, "kind" | "created_at" | "due_on">, override?: string | null): number {
  if (override) return Date.parse(override);
  const created = Date.parse(t.created_at);
  if (t.due_on) {
    const end = Date.parse(`${t.due_on}T23:59:59Z`);
    if (end > created) return end;
  }
  return created + SLA_HOURS[t.kind] * HOUR;
}

/** Late once past due. Due soon inside the last quarter of the span, at most 24 hours before. Closed tickets have none. */
export function slaState(t: Pick<Ticket, "status" | "kind" | "created_at" | "due_on">, now: number, override?: string | null): SlaState | null {
  if (isClosed(t)) return null;
  const due = dueAt(t, override);
  if (now > due) return "late";
  const soon = Math.min(24 * HOUR, (due - Date.parse(t.created_at)) / 4);
  return due - now <= soon ? "due_soon" : "on_time";
}

/* ---------- views ---------- */

export const COLUMNS = ["sla", "age", "updated", "link"] as const;
export type Column = (typeof COLUMNS)[number];
export const COLUMN_LABEL: Record<Column, string> = { sla: "Due and SLA", age: "Age", updated: "Last update", link: "Stop or machine" };

export interface Preset {
  sla: SlaState | "";
  due_today: boolean;
  waiting: boolean;
  /** Only these kinds (a department's starter view). Empty: every kind. */
  kinds: TicketKind[];
}
export const NO_PRESET: Preset = { sla: "", due_today: false, waiting: false, kinds: [] };

export interface ViewConfig { filters: Filters; preset: Preset; sort: SortKey; columns: Column[] }
export const BASE_CONFIG: ViewConfig = { filters: NO_FILTERS, preset: NO_PRESET, sort: "smart", columns: [...COLUMNS] };

export interface TicketView { id: string; name: string; scope: "personal" | "team"; mine: boolean; config: ViewConfig }

export const presetActive = (p: Preset) => !!(p.sla || p.due_today || p.waiting || p.kinds.length);
export const samePreset = (a: Preset, b: Preset) => a.sla === b.sla && a.due_today === b.due_today && a.waiting === b.waiting && a.kinds.join() === b.kinds.join();
export const sameView = (a: ViewConfig, filters: Filters, preset: Preset) => sameFilters(a.filters, filters) && samePreset(a.preset, preset);

/** Ticket kinds a department's own queue holds (docs/departments.md, brief 227). Others see every kind. */
export const DEPARTMENT_KINDS: Record<string, TicketKind[]> = {
  maintenance: ["work_order"], quality: ["quality_hold", "rework"], controls: ["controls_check"], production: ["follow_up"],
  continuous_improvement: ["improvement"],
};

export interface Starter { id: string; name: string; config: ViewConfig }

/** The five views everyone starts with. "Due today" and "Breaching SLA" hold the department's kinds. */
export function starterViews(department: string | null, homeLineId: string | null): Starter[] {
  const kinds = DEPARTMENT_KINDS[department ?? ""] ?? [];
  const make = (id: string, name: string, filters: Partial<Filters>, preset: Partial<Preset> = {}, sort: SortKey = "smart"): Starter =>
    ({ id: `starter:${id}`, name, config: { filters: { ...NO_FILTERS, ...filters }, preset: { ...NO_PRESET, ...preset }, sort, columns: [...COLUMNS] } });
  return [
    make("my-open", "My open", { mine: true }),
    make("due-today", "Due today", {}, { due_today: true, kinds }, "due"),
    make("breaching", "Breaching SLA", {}, { sla: "late", kinds }, "oldest"),
    make("waiting-on-me", "Waiting on me", {}, { waiting: true }),
    ...(homeLineId ? [make("this-line", "This line", { line: homeLineId })] : []),
  ];
}

export interface ViewContext { today: string; now: number; viewer: Pick<Viewer, "id" | "admin">; due?: (id: string) => string | null | undefined }

/** Assigned to me and not started, or routed to me and not taken. */
export function waitingOnMe(t: Ticket, meId: string): boolean {
  if (isClosed(t)) return false;
  if ((t.status === "new" || t.status === "todo") && t.assignees.some((a) => a.id === meId)) return true;
  return t.routing?.target?.id === meId && !t.routing.accepted_by;
}

export function matchesPreset(t: Ticket, p: Preset, ctx: ViewContext): boolean {
  if (p.kinds.length && !p.kinds.includes(t.kind)) return false;
  if (p.sla && slaState(t, ctx.now, ctx.due?.(t.id)) !== p.sla) return false;
  if (p.due_today && (isClosed(t) || (t.due_on !== ctx.today && dayOf(new Date(dueAt(t, ctx.due?.(t.id)))) !== ctx.today))) return false;
  return !p.waiting || waitingOnMe(t, ctx.viewer.id);
}

export function applyView(tickets: Ticket[], filters: Filters, preset: Preset, ctx: ViewContext): Ticket[] {
  return applyFilters(tickets.filter((t) => canSee(t, ctx.viewer)), filters, ctx.today, ctx.viewer).filter((t) => matchesPreset(t, preset, ctx));
}

const SORTS: SortKey[] = ["smart", "newest", "oldest", "updated", "priority", "due"];
const KINDS = Object.keys(SLA_HOURS) as TicketKind[];

/** Sanitise a stored view (browser or server JSON). Anything unexpected is dropped. */
export function readConfig(raw: unknown): ViewConfig {
  const r = (raw && typeof raw === "object" ? raw : {}) as Record<string, unknown>;
  const p = (r.preset && typeof r.preset === "object" ? r.preset : {}) as Record<string, unknown>;
  return {
    filters: readFilters(r.filters),
    preset: {
      sla: p.sla === "late" || p.sla === "due_soon" || p.sla === "on_time" ? p.sla : "",
      due_today: p.due_today === true, waiting: p.waiting === true,
      kinds: Array.isArray(p.kinds) ? p.kinds.filter((k): k is TicketKind => KINDS.includes(k as TicketKind)) : [],
    },
    sort: SORTS.includes(r.sort as SortKey) ? (r.sort as SortKey) : "smart",
    columns: Array.isArray(r.columns) ? COLUMNS.filter((c) => (r.columns as unknown[]).includes(c)) : [...COLUMNS],
  };
}

/* ---------- keyboard ---------- */

export type KeyAction = "down" | "up" | "select" | "assign" | "label" | "close";
const KEYS: Record<string, KeyAction> = { j: "down", k: "up", x: "select", a: "assign", l: "label", e: "close" };

export function keyAction(e: { key: string; ctrlKey?: boolean; metaKey?: boolean; altKey?: boolean; shiftKey?: boolean }, typing: boolean): KeyAction | null {
  if (typing || e.ctrlKey || e.metaKey || e.altKey || e.shiftKey) return null;
  return KEYS[e.key] ?? null;
}

export const moveCursor = (at: number, step: 1 | -1, count: number) => (count ? Math.min(count - 1, Math.max(0, at + step)) : 0);

/* ---------- linked stop or machine ---------- */

export function linkedPlace(t: Ticket, serverStop?: { label: string; href: string | null } | null): { label: string; href: string | null } | null {
  const link = t.links.find((l) => l.target === "stop");
  const stop = serverStop ?? (link ? { label: link.label, href: link.href } : t.source.kind === "stop" ? { label: t.source.label, href: t.source.href } : null);
  if (stop) return stop;
  // The machine is named, not linked: a row's one link is the ticket itself.
  return t.machine_id ? { label: t.machine_name ?? "Machine", href: null } : null;
}

/* ---------- mentions (the browser demo; signed in, the server keeps them) ---------- */

export interface Mention { id: string; ticket_id: string; number: string; title: string; by: string; at: string }

/** Comments by someone else that name me, newest first, one per comment, only on tickets I may open. */
export function mentionsFor(tickets: Ticket[], me: { id: string; name: string; admin: boolean }): Mention[] {
  const needle = new RegExp(`@${me.name.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}(?![\\p{L}\\p{N}])`, "iu");
  const out: Mention[] = [];
  for (const t of tickets) {
    if (!canSee(t, me)) continue;
    for (const a of t.activity) {
      if (isComment(a) && !a.struck_at && a.by.id !== me.id && needle.test(a.note ?? "")) out.push({ id: a.id, ticket_id: t.id, number: t.number, title: t.title, by: a.by.name, at: a.at });
    }
  }
  return out.sort((a, b) => b.at.localeCompare(a.at));
}
