/**
 * The palette's actions (brief 255). Each one is a link to the page that owns the form, with the line, machine,
 * ticket and title already in the query. Nothing here writes anything: the form's own Save does. Access is the
 * permission inventory (`allowed`) plus the page access matrix (`canOpen`); an action either one refuses is not listed.
 */
export type ContextKey = "line" | "machine" | "ticket";
export interface ActionArgs { lineId?: string | null; machineId?: string | null; ticketId?: string | null; title?: string }
export interface ActionContext { lineId?: string | null; machineId?: string | null; ticketId?: string | null }
export interface ActionAccess { canOpen: (pageKey: string) => boolean; allowed: (permission: string) => boolean }

export interface ActionDef {
  id: string;
  label: string;
  /** What you can type to pick it, longest first wins: "new ticket" over "ticket". */
  verbs: string[];
  keywords: string[];
  /** Which page context it can use. It is "here" when one of these is known. */
  uses: ContextKey[];
  /** Cannot run without this (assign needs a ticket). */
  requires?: ContextKey;
  permission?: string;
  page: string;
  shortcut?: string;
  href: (a: ActionArgs) => string;
}

const q = (path: string, params: Record<string, string | null | undefined>): string => {
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v) p.set(k, v);
  const s = p.toString();
  return s ? `${path}?${s}` : path;
};
const enc = encodeURIComponent;

export const ACTIONS: ActionDef[] = [
  { id: "new-ticket", label: "New ticket", verbs: ["new ticket", "ticket", "tkt"], keywords: ["create", "issue", "problem", "report"], uses: ["machine", "line"],
    permission: "tickets.create", page: "tickets", shortcut: "C",
    href: (a) => q("/tickets/new", { from: a.machineId ? "machine" : undefined, machine: a.machineId, line: a.lineId, title: a.title }) },
  { id: "log-downtime", label: "Log downtime", verbs: ["log downtime", "downtime", "log a stop", "stop"], keywords: ["stop", "down", "breakdown", "incident"], uses: ["machine", "line"],
    page: "incidents",
    href: (a) => q("/incidents/new", { machine: a.machineId, source: a.machineId ? "machine" : undefined, line: a.lineId, title: a.title }) },
  { id: "start-round", label: "Start a round", verbs: ["start round", "start a round", "round"], keywords: ["walkdown", "inspection", "check"], uses: ["machine", "line"],
    page: "rounds",
    href: (a) => q(a.lineId ? `/lines/${enc(a.lineId)}/rounds` : "/floor/rounds", { machine: a.machineId, start: "1" }) },
  { id: "work-order", label: "Open a work order", verbs: ["open work order", "work order", "wo"], keywords: ["maintenance", "repair", "pm"], uses: ["machine", "line"],
    permission: "tickets.create", page: "tickets",
    href: (a) => q("/tickets/new", { kind: "work_order", from: a.machineId ? "machine" : undefined, machine: a.machineId, line: a.lineId, title: a.title }) },
  { id: "snooze-alert", label: "Snooze an alert", verbs: ["snooze alert", "snooze"], keywords: ["mute", "quiet", "silence", "alarm"], uses: ["machine", "line"],
    page: "alerts",
    href: (a) => q("/alerts", { snooze: "1", machine: a.machineId, line: a.lineId }) },
  { id: "line-book-note", label: "Add a note to the line book", verbs: ["add note", "note"], keywords: ["line book", "knowledge", "tip", "write down"], uses: ["machine", "line"],
    permission: "line_book.edit_general", page: "book",
    href: (a) => q("/book", { new: "note", machine: a.machineId, line: a.lineId, text: a.title }) },
  { id: "assign-me", label: "Assign to me", verbs: ["assign to me", "assign me", "assign"], keywords: ["take", "mine", "own", "ticket"], uses: ["ticket"], requires: "ticket",
    permission: "tickets.assign", page: "tickets",
    href: (a) => q(`/tickets/${enc(a.ticketId ?? "")}`, { assign: "me" }) },
];

export const ACTION_VERBS = ACTIONS.map((a) => ({ id: a.id, verbs: a.verbs }));
export const actionById = (id: string): ActionDef | undefined => ACTIONS.find((a) => a.id === id);

/** An action is listed only when the person may open its page, holds its permission, and its required context is known. */
export function visibleActions(ctx: ActionContext, access: ActionAccess): ActionDef[] {
  const have: Record<ContextKey, boolean> = { line: !!ctx.lineId, machine: !!ctx.machineId, ticket: !!ctx.ticketId };
  return ACTIONS.filter((a) => access.canOpen(a.page) && (!a.permission || access.allowed(a.permission)) && (!a.requires || have[a.requires]));
}

export const isHere = (a: ActionDef, ctx: ActionContext): boolean =>
  a.uses.some((k) => (k === "machine" ? !!ctx.machineId : k === "line" ? !!ctx.lineId : !!ctx.ticketId));

export const hrefFor = (a: ActionDef, args: ActionArgs): string => a.href(args);
