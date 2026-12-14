/**
 * Pure rules for tickets (brief 195), unit-tested in logic.test.ts: statuses, owner required, who can see a ticket,
 * the comment edit window, numbering, filters, following and comment text. No React, no storage.
 */
import {
  CLOSE_REASONS, NO_FILTERS, PRIORITIES, STATUSES, TICKET_KINDS, UNASSIGNED, WAIT_REASONS,
  type Activity, type Attachment, type CloseReason, type EntryType, type Filters, type LinkKind, type Order, type OrderSource,
  type OrderStatus, type Person, type Priority, type SavedView, type SortKey, type SourceKind, type Ticket, type TicketKind,
  type TicketLink, type TicketStatus, type Viewer, type WaitReason,
} from "./types";

export const STATUS_LABEL: Record<OrderStatus, string> = {
  new: "New", todo: "To do", in_progress: "In progress", waiting: "Waiting", done: "Done", verified: "Verified",
  open: "New", assigned: "To do", waiting_parts: "Waiting",
};
export const PRIORITY_LABEL: Record<Priority, string> = { urgent: "Urgent", high: "High", normal: "Normal", low: "Low" };
export const KIND_LABEL: Record<TicketKind, string> = {
  work_order: "Work order", quality_hold: "Quality hold", rework: "Rework", controls_check: "Controls check",
  follow_up: "Follow-up", improvement: "Improvement idea",
};
export const WAIT_LABEL: Record<WaitReason, string> = { parts: "Parts", vendor: "Vendor", approval: "Approval" };
export const CLOSE_LABEL: Record<CloseReason, string> = { fixed: "Fixed", not_a_problem: "Not a problem", duplicate: "Duplicate", wont_fix: "Won't fix" };
export const LINK_LABEL: Record<LinkKind, string> = { blocks: "Blocks", caused_by: "Caused by", duplicate_of: "Duplicate of", related: "Related to" };
const PRIORITY_RANK: Record<Priority, number> = { urgent: 0, high: 1, normal: 2, low: 3 };

/** A comment can be deleted by its author for this long; after that it is struck through and stays in the record. */
export const COMMENT_DELETE_MINUTES = 15;
export const MAX_FILE_BYTES = 25 * 1024 * 1024;
export const MAX_TITLE = 200;
export const MAX_COMMENT = 4000;

export class TicketError extends Error {
  constructor(public code: string, message: string) { super(message); this.name = "TicketError"; }
}

/** Local calendar day as YYYY-MM-DD. */
export function dayOf(d: Date): string {
  const p = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`;
}

export function whenText(iso: string): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  const p = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`;
}

/** "3 h", "2 d": how old a ticket is, for the list row. */
export function ageText(iso: string, now: Date): string {
  const min = Math.max(0, Math.round((now.getTime() - new Date(iso).getTime()) / 60000));
  if (!Number.isFinite(min)) return "";
  if (min < 60) return `${Math.max(1, min)} min`;
  if (min < 1440) return `${Math.round(min / 60)} h`;
  if (min < 43200) return `${Math.round(min / 1440)} d`;
  return `${Math.round(min / 43200)} mo`;
}

/* ---------- statuses ---------- */

export const isClosed = (o: Pick<Order, "status">) => o.status === "done" || o.status === "verified";
export const isDone = isClosed;

/** Overdue = not closed and due before today. */
export function isOverdue(o: Pick<Order, "status" | "due_on">, today: string): boolean {
  return !isClosed(o) && !!o.due_on && o.due_on < today;
}
export function isDueToday(o: Pick<Order, "status" | "due_on">, today: string): boolean {
  return !isClosed(o) && o.due_on === today;
}

export interface MoveOptions { wait_reason?: WaitReason | null; close_reason?: CloseReason | null; duplicate_of?: string | null }

/**
 * Whether a ticket may go to a status, and what is still needed. The rules:
 *  - Waiting needs one reason (parts, vendor or approval).
 *  - Done is closed as "fixed" unless another reason is given; "duplicate" also names the other ticket (and not itself).
 *  - Verified only follows Done (the fix check, or a person, confirms the fix held).
 *  - A closed ticket can be reopened to any open status; the closed reason is cleared.
 */
export function checkMove(t: Pick<Ticket, "id" | "status" | "wait_reason"> & { routing?: Ticket["routing"] }, to: TicketStatus, o: MoveOptions = {}): { ok: true } | { ok: false; code: string; message: string } {
  if (!STATUSES.includes(to)) return { ok: false, code: "TICKET_STATUS_UNKNOWN", message: "That status does not exist." };
  if (to === "waiting") {
    const r = o.wait_reason ?? t.wait_reason;
    if (!r || !WAIT_REASONS.includes(r)) return { ok: false, code: "TICKET_WAIT_REASON_REQUIRED", message: "Say what it is waiting for: parts, vendor or approval." };
  }
  if (to === "done") {
    const r = o.close_reason ?? "fixed";
    if (!CLOSE_REASONS.includes(r)) return { ok: false, code: "TICKET_CLOSE_REASON_UNKNOWN", message: "Pick why it is closed: fixed, not a problem, duplicate or won't fix." };
    if (r === "duplicate") {
      const d = o.duplicate_of ?? null;
      if (!d) return { ok: false, code: "TICKET_DUPLICATE_TARGET_REQUIRED", message: "Pick the ticket this duplicates." };
      if (d === t.id) return { ok: false, code: "TICKET_DUPLICATE_OF_SELF", message: "A ticket cannot be a duplicate of itself." };
    }
  }
  if (to === "done" || to === "verified") {
    const open = (t.routing?.signoffs ?? []).filter((x) => !x.done_at);
    if (open.length) return { ok: false, code: "TICKET_SIGNOFF_REQUIRED", message: `It cannot close until ${open.map((x) => x.team_name).join(" and ")} signs off: ${open.map((x) => x.label).join(", ")}.` };
  }
  if (to === "verified" && t.status !== "done" && t.status !== "verified") return { ok: false, code: "TICKET_VERIFY_NEEDS_DONE", message: "Only a done ticket can be verified." };
  return { ok: true };
}

/** Old stored statuses -> today's. */
export function normalizeStatus(s: string): TicketStatus {
  if (s === "open") return "new";
  if (s === "assigned") return "todo";
  if (s === "waiting_parts") return "waiting";
  return (STATUSES as readonly string[]).includes(s) ? (s as TicketStatus) : "new";
}

/* ---------- numbering ---------- */

export const FIRST_NUMBER = 1001;
export const seqOf = (number: string): number => Number(/(\d+)$/.exec(number)?.[1] ?? 0);
export const numberText = (seq: number) => `#${seq}`;

/** The next number in a plant: one more than the highest seen, never reused. */
export function nextNumber(tickets: Pick<Order, "number">[]): string {
  const max = tickets.reduce((m, o) => Math.max(m, seqOf(o.number)), FIRST_NUMBER - 1);
  return numberText(max + 1);
}

/** "#1042", "1042" or "ticket 1042" -> 1042; otherwise null. Used by search and #links. */
export function parseNumberQuery(q: string): number | null {
  const m = /^\s*(?:ticket\s*)?#?(\d{1,7})\s*$/i.exec(q);
  return m ? Number(m[1]) : null;
}

/* ---------- visibility ---------- */

/** Everyone in the plant can open a ticket unless it is Restricted: then only its owner, assignees and admins. */
export function canSee(t: Pick<Ticket, "restricted" | "owner" | "assignees">, v: Pick<Viewer, "id" | "admin">): boolean {
  if (!t.restricted) return true;
  return v.admin || t.owner.id === v.id || t.assignees.some((a) => a.id === v.id);
}
export const visibleTo = (tickets: Ticket[], v: Viewer): Ticket[] => tickets.filter((t) => canSee(t, v));

/* ---------- comments ---------- */

export const isComment = (a: Activity) => a.type === "comment";

/** What the author may do with a comment now: edit always (until struck), delete only inside the window. */
export function commentRights(a: Activity, me: Pick<Person, "id">, now: Date): { edit: boolean; remove: "delete" | "strike" | null } {
  if (!isComment(a) || a.by.id !== me.id || a.struck_at) return { edit: false, remove: null };
  const age = (now.getTime() - new Date(a.at).getTime()) / 60000;
  return { edit: true, remove: age <= COMMENT_DELETE_MINUTES ? "delete" : "strike" };
}

/* ---------- comment text: bold, lists, @mentions, #ticket links, machine links ---------- */

export type Inline =
  | { t: "text"; text: string } | { t: "bold"; text: string }
  | { t: "mention"; text: string; person: Person } | { t: "ticket"; text: string; number: string }
  | { t: "machine"; text: string; id: string };
export type Block = { t: "p"; inline: Inline[] } | { t: "list"; items: Inline[][] };
export interface TextContext { people: Person[]; machines: { id: string; name: string }[] }

const escapeRe = (s: string) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");

export function parseInline(line: string, ctx: TextContext): Inline[] {
  const names = ctx.people.map((p) => p.name).sort((a, b) => b.length - a.length);
  const machines = [...ctx.machines].filter((m) => m.name.length >= 3).sort((a, b) => b.name.length - a.name.length);
  // Four capture groups, always present (an empty alternative never matches), so indexes stay fixed.
  const NEVER = "(?!)()";
  const re = new RegExp([
    "\\*\\*([^*\\n]+)\\*\\*",
    names.length ? `@(${names.map(escapeRe).join("|")})(?![\\p{L}\\p{N}])` : "(?!)()",
    "#(\\d{1,7})(?![\\p{L}\\p{N}])",
    machines.length ? `(?<![\\p{L}\\p{N}@#])(${machines.map((m) => escapeRe(m.name)).join("|")})(?![\\p{L}\\p{N}])` : NEVER,
  ].map((g) => `(?:${g})`).join("|"), "giu");
  const out: Inline[] = [];
  let last = 0;
  for (const m of line.matchAll(re)) {
    const idx = m.index ?? 0;
    if (idx > last) out.push({ t: "text", text: line.slice(last, idx) });
    const [, bold, mention, tix, mach] = m;
    if (bold) out.push({ t: "bold", text: bold });
    else if (mention) { const p = ctx.people.find((x) => x.name.toLowerCase() === mention.toLowerCase()); out.push(p ? { t: "mention", text: `@${p.name}`, person: p } : { t: "text", text: m[0] }); }
    else if (tix) out.push({ t: "ticket", text: `#${Number(tix)}`, number: `#${Number(tix)}` });
    else if (mach) { const mm = machines.find((x) => x.name.toLowerCase() === mach.toLowerCase()); out.push(mm ? { t: "machine", text: m[0], id: mm.id } : { t: "text", text: m[0] }); }
    else out.push({ t: "text", text: m[0] });
    last = idx + m[0].length;
  }
  if (last < line.length) out.push({ t: "text", text: line.slice(last) });
  return out;
}

/** Plain text in, blocks out. Lines starting "- " or "* " make a list; a blank line ends a paragraph. */
export function parseBody(text: string, ctx: TextContext): Block[] {
  const blocks: Block[] = [];
  let para: string[] = [];
  let list: Inline[][] | null = null;
  const flushPara = () => { if (para.length) { blocks.push({ t: "p", inline: parseInline(para.join("\n"), ctx) }); para = []; } };
  const flushList = () => { if (list) { blocks.push({ t: "list", items: list }); list = null; } };
  for (const raw of text.replace(/\r\n?/g, "\n").split("\n")) {
    const li = /^\s*[-*]\s+(.*)$/.exec(raw);
    if (li) { flushPara(); (list ??= []).push(parseInline(li[1], ctx)); continue; }
    flushList();
    if (!raw.trim()) flushPara(); else para.push(raw);
  }
  flushPara(); flushList();
  return blocks;
}

/** People named with @ in a text. */
export function mentionsIn(text: string, people: Person[]): Person[] {
  const found = new Map<string, Person>();
  for (const b of parseBody(text, { people, machines: [] })) {
    const all = b.t === "p" ? b.inline : b.items.flat();
    for (const i of all) if (i.t === "mention") found.set(i.person.id, i.person);
  }
  return [...found.values()];
}

/** Ticket numbers named with # in a text (e.g. "#1042"), in order, without repeats. */
export function ticketRefsIn(text: string): string[] {
  const seen = new Set<string>();
  for (const m of text.matchAll(/#(\d{1,7})(?![\p{L}\p{N}])/gu)) seen.add(`#${Number(m[1])}`);
  return [...seen];
}

/* ---------- following and notifications ---------- */

const addPerson = (list: Person[], p: Person | null | undefined): Person[] => (!p || list.some((x) => x.id === p.id) ? list : [...list, p]);

/** Owner, assignees, commenters and @mentioned people follow on their own. */
export function withFollowers(t: Ticket, extra: (Person | null | undefined)[] = []): Ticket {
  let f = t.followers;
  f = addPerson(f, t.owner);
  for (const a of t.assignees) f = addPerson(f, a);
  for (const p of extra) f = addPerson(f, p);
  return f === t.followers ? t : { ...t, followers: f };
}

export interface Notice { id: string; ticket_id: string; number: string; title: string; to: string; at: string; text: string; read: boolean }

/** Who is told about a comment or a status change: every follower except the person who did it. */
export function noticeTargets(t: Pick<Ticket, "followers">, by: Person): Person[] {
  return t.followers.filter((p) => p.id !== by.id);
}

/** In-app notices for one change: only comments and status changes tell people. */
export function noticesFor(before: Ticket, after: Ticket, c: Change, by: Person, at: string, newId: () => string): Notice[] {
  if (c.kind !== "comment" && c.kind !== "note" && c.kind !== "status") return [];
  const last = after.activity[after.activity.length - 1];
  if (!last) return [];
  const text = c.kind === "status" ? last.text : `${by.name} commented`;
  const targets = noticeTargets(c.kind === "status" ? before : after, by);
  return targets.map((p) => ({ id: newId(), ticket_id: after.id, number: after.number, title: after.title, to: p.id, at, text, read: false }));
}

/* ---------- changes (each one records who and when) ---------- */

export type Change =
  | { kind: "assign"; to: Person | null }
  | { kind: "assignees"; to: Person[] }
  | { kind: "owner"; to: Person }
  | ({ kind: "status"; to: OrderStatus } & MoveOptions)
  | { kind: "due"; to: string | null }
  | { kind: "priority"; to: Priority }
  | { kind: "ticket_kind"; to: TicketKind }
  | { kind: "team"; to: string }
  | { kind: "labels"; to: string[] }
  | { kind: "place"; machine_id: string | null; machine_name: string | null; line_id: string | null; line_name: string | null }
  | { kind: "restricted"; to: boolean }
  | { kind: "title"; to: string }
  | { kind: "description"; to: string }
  | { kind: "parts"; to: string }
  | { kind: "note"; text: string }
  | { kind: "comment"; text: string; attachments?: Attachment[]; people?: Person[] }
  | { kind: "link"; link: TicketLink }
  | { kind: "unlink"; id: string }
  | { kind: "attach"; attachments: Attachment[] }
  | { kind: "follow"; on: boolean };

const ENTRY: Record<Change["kind"], EntryType> = {
  assign: "assign", assignees: "assign", owner: "owner", status: "status", due: "field", priority: "field", ticket_kind: "field", team: "field",
  labels: "field", place: "field", restricted: "field", title: "field", description: "field", parts: "field", note: "comment", comment: "comment",
  link: "link", unlink: "link", attach: "attachment", follow: "system",
};

const names = (ps: Person[]) => ps.map((p) => p.name).join(", ");

export function describe(c: Change, o: Pick<Order, "status">): string {
  switch (c.kind) {
    case "assign": return c.to ? `Assigned to ${c.to.name}` : "Unassigned";
    case "assignees": return c.to.length ? `Assigned to ${names(c.to)}` : "Unassigned";
    case "owner": return `Owner is now ${c.to.name}`;
    case "status": return `Status: ${STATUS_LABEL[o.status]} → ${STATUS_LABEL[normalizeStatus(c.to)]}`;
    case "due": return c.to ? `Due date set to ${c.to}` : "Due date cleared";
    case "priority": return `Priority set to ${PRIORITY_LABEL[c.to]}`;
    case "ticket_kind": return `Kind set to ${KIND_LABEL[c.to]}`;
    case "team": return c.to.trim() ? `Team set to ${c.to.trim()}` : "Team cleared";
    case "labels": return c.to.length ? `Labels: ${c.to.join(", ")}` : "Labels cleared";
    case "place": return c.machine_name ? `Moved to ${c.machine_name}${c.line_name ? ` · ${c.line_name}` : ""}` : c.line_name ? `Moved to ${c.line_name}` : "Machine cleared";
    case "restricted": return c.to ? "Marked Restricted: only the owner, assignees and admins can open it" : "No longer Restricted: everyone in the plant can open it";
    case "title": return "Title changed";
    case "description": return "Description edited";
    case "parts": return "Parts note updated";
    case "note": return "Comment";
    case "comment": return "Comment";
    case "link": return `${LINK_LABEL[c.link.kind]} ${c.link.label}`;
    case "unlink": return "Link removed";
    case "attach": return c.attachments.length === 1 ? `Attached ${c.attachments[0].name}` : `Attached ${c.attachments.length} files`;
    case "follow": return c.on ? "Following" : "Stopped following";
  }
}

const sameIds = (a: Person[], b: Person[]) => a.length === b.length && a.every((p) => b.some((q) => q.id === p.id));

/** Whether a change would alter the ticket. Bulk changes use it so untouched tickets get no empty history line. */
export function wouldChange(t: Ticket, c: Change): boolean {
  switch (c.kind) {
    case "assign": return c.to ? !(t.assignees.length === 1 && t.assignees[0].id === c.to.id) : t.assignees.length > 0;
    case "assignees": return !sameIds(t.assignees, c.to);
    case "owner": return t.owner.id !== c.to.id;
    case "status": return t.status !== normalizeStatus(c.to) || (normalizeStatus(c.to) === "waiting" && !!c.wait_reason && c.wait_reason !== t.wait_reason);
    case "due": return t.due_on !== c.to;
    case "priority": return t.priority !== c.to;
    case "ticket_kind": return t.kind !== c.to;
    case "team": return t.team !== c.to.trim();
    case "restricted": return t.restricted !== c.to;
    default: return true;
  }
}

/**
 * Apply one change, returning a new ticket. Throws `TicketError` when a rule is broken: an owner is always required,
 * Waiting needs a reason, a duplicate names its original, Verified only follows Done. Giving a "New" ticket an assignee
 * makes it "To do"; taking the last one off a "To do" ticket makes it "New" again.
 */
export function applyChange(t: Ticket, c: Change, by: Person, at: string, id: string, people: Person[] = []): Ticket {
  if (c.kind === "note" && !c.text.trim()) return t;
  if (c.kind === "comment" && !c.text.trim() && !(c.attachments?.length)) return t;
  if ((c.kind === "comment" || c.kind === "note") && c.text.length > MAX_COMMENT) throw new TicketError("TICKET_COMMENT_TOO_LONG", `A comment can be up to ${MAX_COMMENT} characters.`);
  if (c.kind === "title" && !c.to.trim()) throw new TicketError("TICKET_TITLE_REQUIRED", "A ticket needs a title.");
  if (c.kind === "owner" && !c.to?.id) throw new TicketError("TICKET_OWNER_REQUIRED", "A ticket needs an owner.");

  const entry: Activity = { id, at, by, type: ENTRY[c.kind], text: describe(c, t), note: null };
  let next: Ticket = { ...t, updated_at: at };
  let extra: Person[] = [];

  switch (c.kind) {
    case "assign": next.assignees = c.to ? [c.to] : []; break;
    case "assignees": next.assignees = c.to; break;
    case "owner": next.owner = c.to; break;
    case "status": {
      const to = normalizeStatus(c.to);
      const wait_reason = c.wait_reason ?? (c.to === "waiting_parts" ? "parts" : undefined); // the old status already said why
      const opts: MoveOptions = { ...c, wait_reason };
      const ok = checkMove(t, to, opts);
      if (!ok.ok) throw new TicketError(ok.code, ok.message);
      next.status = to;
      next.wait_reason = to === "waiting" ? (wait_reason ?? t.wait_reason) : null;
      if (to === "done") {
        next.close_reason = c.close_reason ?? "fixed";
        next.duplicate_of = next.close_reason === "duplicate" ? c.duplicate_of ?? null : null;
        entry.note = `Closed: ${CLOSE_LABEL[next.close_reason].toLowerCase()}`;
      } else if (to !== "verified") { next.close_reason = null; next.duplicate_of = null; }
      if (to === "waiting" && next.wait_reason) entry.note = `Waiting for ${WAIT_LABEL[next.wait_reason].toLowerCase()}`;
      break;
    }
    case "due": next.due_on = c.to; break;
    case "priority": next.priority = c.to; break;
    case "ticket_kind": next.kind = c.to; break;
    case "team": next.team = c.to.trim().slice(0, 80); break;
    case "labels": next.labels = [...new Set(c.to.map((l) => l.trim().toLowerCase()).filter(Boolean))].slice(0, 12); break;
    case "place": next = { ...next, machine_id: c.machine_id, machine_name: c.machine_name, line_id: c.line_id, line_name: c.line_name }; break;
    case "restricted": next.restricted = c.to; break;
    case "title": next.title = c.to.trim().slice(0, MAX_TITLE); break;
    case "description": next.description = c.to; break;
    case "parts": next.parts_note = c.to.slice(0, 1000); break;
    case "note": entry.note = c.text.trim(); extra = [by]; break;
    case "comment":
      entry.note = c.text.trim();
      entry.attachment_ids = c.attachments?.map((a) => a.id);
      next.attachments = [...next.attachments, ...(c.attachments ?? [])];
      extra = [by, ...mentionsIn(c.text, c.people ?? people)];
      break;
    case "link": next.links = [...next.links.filter((l) => !(l.kind === c.link.kind && l.ref === c.link.ref)), c.link]; break;
    case "unlink": next.links = next.links.filter((l) => l.id !== c.id); break;
    case "attach": next.attachments = [...next.attachments, ...c.attachments]; entry.attachment_ids = c.attachments.map((a) => a.id); break;
    case "follow": next.followers = c.on ? addPerson(next.followers, by) : next.followers.filter((p) => p.id !== by.id); break;
  }

  if (c.kind === "assign" || c.kind === "assignees") {
    const before = t.status;
    if (next.assignees.length && before === "new") next.status = "todo";
    if (!next.assignees.length && before === "todo") next.status = "new";
    if (next.status !== before) entry.text += ` (${STATUS_LABEL[before]} → ${STATUS_LABEL[next.status]})`;
  }
  next.assignee = next.assignees[0] ?? null;
  next.activity = [...t.activity, entry];
  return withFollowers(next, extra);
}

/** Bulk: the same change on every selected id. Tickets that would not change are left untouched. A ticket that breaks a
 *  rule is skipped and reported, so one bad row never blocks the others. */
export function applyBulk(tickets: Ticket[], ids: Set<string>, c: Change, by: Person, at: string, newId: () => string): { tickets: Ticket[]; skipped: { id: string; message: string }[] } {
  const skipped: { id: string; message: string }[] = [];
  const out = tickets.map((t) => {
    if (!ids.has(t.id) || !wouldChange(t, c)) return t;
    try { return applyChange(t, c, by, at, newId()); } catch (e) {
      if (e instanceof TicketError) { skipped.push({ id: t.id, message: e.message }); return t; }
      throw e;
    }
  });
  return { tickets: out, skipped };
}

/** Edit own comment: it then shows "edited". */
export function editComment(t: Ticket, entryId: string, text: string, me: Person, at: string): Ticket {
  const a = t.activity.find((x) => x.id === entryId);
  if (!a || !commentRights(a, me, new Date(at)).edit) throw new TicketError("TICKET_COMMENT_NOT_EDITABLE", "You can only edit your own comments.");
  if (!text.trim()) throw new TicketError("TICKET_COMMENT_EMPTY", "A comment cannot be empty.");
  if (text.length > MAX_COMMENT) throw new TicketError("TICKET_COMMENT_TOO_LONG", `A comment can be up to ${MAX_COMMENT} characters.`);
  return { ...t, activity: t.activity.map((x) => (x.id === entryId ? { ...x, note: text.trim(), edited_at: at } : x)) };
}

/** Remove own comment: deleted inside 15 minutes, struck through after that (the text stays, so the record is honest). */
export function removeComment(t: Ticket, entryId: string, me: Person, at: string): Ticket {
  const a = t.activity.find((x) => x.id === entryId);
  if (!a) return t;
  const r = commentRights(a, me, new Date(at));
  if (!r.remove) throw new TicketError("TICKET_COMMENT_NOT_REMOVABLE", "You can only remove your own comments.");
  if (r.remove === "delete") return { ...t, activity: t.activity.filter((x) => x.id !== entryId) };
  return { ...t, activity: t.activity.map((x) => (x.id === entryId ? { ...x, struck_at: at } : x)) };
}

/* ---------- making a ticket ---------- */

export interface NewTicket {
  title: string;
  description?: string;
  kind?: TicketKind;
  priority?: Priority;
  owner: Person | null;
  assignees?: Person[];
  team?: string;
  labels?: string[];
  machine_id?: string | null; machine_name?: string | null; line_id?: string | null; line_name?: string | null;
  due_on?: string | null;
  restricted?: boolean;
  attachments?: Attachment[];
  source?: OrderSource;
  fault_code?: string | null; stop_minutes?: number | null; cause?: string | null; cause_source?: string | null;
  links?: TicketLink[];
  note?: string;
}

export const MANUAL_SOURCE: OrderSource = { kind: "manual", id: null, label: "Created here", href: null };

/** The owner a new ticket starts with: the machine's owner if known, else the line's owner, else nobody (the person must pick). */
export function defaultOwner(machineOwner: Person | null | undefined, lineOwner: Person | null | undefined): Person | null {
  return machineOwner ?? lineOwner ?? null;
}

export function buildTicket(n: NewTicket, existing: Pick<Order, "number">[], by: Person, at: string, ids: () => string): Ticket {
  const title = n.title.trim();
  if (!title) throw new TicketError("TICKET_TITLE_REQUIRED", "A ticket needs a title.");
  if (title.length > MAX_TITLE) throw new TicketError("TICKET_TITLE_TOO_LONG", `A title can be up to ${MAX_TITLE} characters.`);
  if (!n.owner?.id) throw new TicketError("TICKET_OWNER_REQUIRED", "A ticket needs an owner: the person accountable for it.");
  const assignees = n.assignees ?? [];
  const source = n.source ?? MANUAL_SOURCE;
  const t: Ticket = {
    id: ids(), number: nextNumber(existing), title, description: (n.description ?? "").trim(),
    kind: n.kind ?? "work_order", status: assignees.length ? "todo" : "new", priority: n.priority ?? "normal",
    owner: n.owner, assignees, assignee: assignees[0] ?? null, team: (n.team ?? "").trim(),
    labels: [...new Set((n.labels ?? []).map((l) => l.trim().toLowerCase()).filter(Boolean))],
    machine_id: n.machine_id ?? null, machine_name: n.machine_name ?? null, line_id: n.line_id ?? null, line_name: n.line_name ?? null,
    due_on: n.due_on ?? null, created_at: at, created_by: by, updated_at: at, source,
    fault_code: n.fault_code ?? null, stop_minutes: n.stop_minutes ?? null, cause: n.cause ?? null, cause_source: n.cause_source ?? null,
    restricted: !!n.restricted, attachments: n.attachments ?? [], links: n.links ?? [], wait_reason: null, close_reason: null, duplicate_of: null,
    followers: [], project: null, parts_note: "",
    activity: [{ id: ids(), at, by, type: "created", text: source.kind === "manual" ? "Created" : `Created from ${source.label}`, attachment_ids: (n.attachments ?? []).map((a) => a.id) }],
  };
  if (n.note?.trim()) t.activity.push({ id: ids(), at, by, type: "comment", text: "Comment", note: n.note.trim() });
  return withFollowers(t, [by]);
}

/** Read what an older version saved (brief 179 work orders): same history, kind "Work order", new status names,
 *  numbers kept in order as #1001, #1002 … Idempotent: a ticket passes through unchanged. */
export function migrateOrder(raw: unknown, index = 0): Ticket | null {
  if (!raw || typeof raw !== "object") return null;
  const o = raw as Partial<Ticket> & Record<string, unknown>;
  if (typeof o.id !== "string" || typeof o.title !== "string" || !o.created_by) return null;
  const legacyNumber = typeof o.number === "string" ? o.number : "";
  const number = /^#\d+$/.test(legacyNumber) ? legacyNumber : numberText(FIRST_NUMBER - 1 + (seqOf(legacyNumber) || index + 1));
  const assignees = Array.isArray(o.assignees) ? (o.assignees as Person[]) : o.assignee ? [o.assignee as Person] : [];
  const owner = (o.owner as Person | undefined) ?? (o.assignee as Person | null | undefined) ?? (o.created_by as Person);
  const status = normalizeStatus(String(o.status ?? "new"));
  const t: Ticket = {
    ...(o as unknown as Order),
    number, status, kind: TICKET_KINDS.includes(o.kind as TicketKind) ? (o.kind as TicketKind) : "work_order",
    description: typeof o.description === "string" ? o.description : "",
    owner, assignees, assignee: assignees[0] ?? null, team: typeof o.team === "string" ? o.team : "",
    labels: Array.isArray(o.labels) ? (o.labels as string[]) : [], links: Array.isArray(o.links) ? (o.links as TicketLink[]) : [],
    attachments: Array.isArray(o.attachments) ? (o.attachments as Attachment[]) : [], restricted: o.restricted === true,
    wait_reason: String(o.status) === "waiting_parts" ? "parts" : ((o.wait_reason as WaitReason | null) ?? (status === "waiting" ? "parts" : null)),
    close_reason: (o.close_reason as CloseReason | null) ?? (status === "done" ? "fixed" : null),
    duplicate_of: (o.duplicate_of as string | null) ?? null, followers: Array.isArray(o.followers) ? (o.followers as Person[]) : [],
    project: (o.project as string | null) ?? null, parts_note: typeof o.parts_note === "string" ? o.parts_note : "",
    priority: (PRIORITIES as readonly string[]).includes(String(o.priority)) ? (o.priority as Priority) : "normal",
    activity: Array.isArray(o.activity) ? (o.activity as Activity[]).map((a) => ({ ...a, type: a.type ?? (a.note ? "comment" : "system") })) : [],
  };
  return withFollowers(t);
}

/* ---------- filters, sort, counts ---------- */

export type Dim = "status" | "kind" | "owner" | "assignee" | "team" | "label" | "priority" | "line" | "machine";
const DIMS: Dim[] = ["status", "kind", "owner", "assignee", "team", "label", "priority", "line", "machine"];

export interface Me { id: string }

function dimValues(t: Ticket, dim: Dim): string[] {
  switch (dim) {
    case "status": return [t.status];
    case "kind": return [t.kind];
    case "owner": return [t.owner.id];
    case "assignee": return t.assignees.length ? t.assignees.map((a) => a.id) : [UNASSIGNED];
    case "team": return [t.team];
    case "label": return t.labels;
    case "priority": return [t.priority];
    case "line": return [t.line_id ?? ""];
    case "machine": return [t.machine_id ?? ""];
  }
}

export const searchText = (t: Ticket) => [t.number, t.title, t.description, t.machine_name, t.line_name, t.fault_code, t.owner.name, ...t.assignees.map((a) => a.name), ...t.labels].join(" ").toLowerCase();

export function matches(t: Ticket, f: Filters, today: string, me: Me, skip?: Dim | "overdue"): boolean {
  for (const dim of DIMS) {
    if (dim === skip || !f[dim]) continue;
    if (!dimValues(t, dim).includes(f[dim])) return false;
  }
  if (f.q.trim()) {
    const num = parseNumberQuery(f.q);
    if (num !== null) { if (seqOf(t.number) !== num) return false; }
    else if (!f.q.toLowerCase().split(/\s+/).filter(Boolean).every((w) => searchText(t).includes(w))) return false;
  }
  if (f.mine && !(t.owner.id === me.id || t.assignees.some((a) => a.id === me.id))) return false;
  if (f.following && !t.followers.some((p) => p.id === me.id)) return false;
  return skip === "overdue" || !f.overdue || isOverdue(t, today);
}

export const applyFilters = (ts: Ticket[], f: Filters, today: string, me: Me): Ticket[] => ts.filter((t) => matches(t, f, today, me));

/** Count per option of one filter, with every OTHER filter applied (what you would get by picking it). */
export function facetCounts(ts: Ticket[], f: Filters, dim: Dim, today: string, me: Me): Map<string, number> {
  const out = new Map<string, number>();
  for (const t of ts) if (matches(t, f, today, me, dim)) for (const v of new Set(dimValues(t, dim))) out.set(v, (out.get(v) ?? 0) + 1);
  return out;
}

export function overdueCount(ts: Ticket[], f: Filters, today: string, me: Me): number {
  return ts.filter((t) => matches(t, f, today, me, "overdue") && isOverdue(t, today)).length;
}

export function activeFilterCount(f: Filters): number {
  return DIMS.filter((d) => f[d]).length + (f.overdue ? 1 : 0) + (f.mine ? 1 : 0) + (f.following ? 1 : 0) + (f.q.trim() ? 1 : 0);
}

export function sameFilters(a: Filters, b: Filters): boolean {
  return (Object.keys(NO_FILTERS) as (keyof Filters)[]).every((k) => a[k] === b[k]);
}

export function sortTickets(ts: Ticket[], today: string, by: SortKey = "smart"): Ticket[] {
  const arr = [...ts];
  const newest = (a: Ticket, b: Ticket) => seqOf(b.number) - seqOf(a.number);
  switch (by) {
    case "newest": return arr.sort(newest);
    case "oldest": return arr.sort((a, b) => -newest(a, b));
    case "updated": return arr.sort((a, b) => b.updated_at.localeCompare(a.updated_at) || newest(a, b));
    case "priority": return arr.sort((a, b) => PRIORITY_RANK[a.priority] - PRIORITY_RANK[b.priority] || newest(a, b));
    case "due": return arr.sort((a, b) => (a.due_on ?? "9999-99-99").localeCompare(b.due_on ?? "9999-99-99") || newest(a, b));
    default: {
      const key = (o: Ticket) => [isClosed(o) ? 1 : 0, isOverdue(o, today) ? 0 : 1, o.due_on ?? "9999-99-99", PRIORITY_RANK[o.priority]] as const;
      return arr.sort((a, b) => {
        const ka = key(a), kb = key(b);
        for (let i = 0; i < ka.length; i++) if (ka[i] !== kb[i]) return ka[i] < kb[i] ? -1 : 1;
        return newest(a, b);
      });
    }
  }
}

/** Open / Closed tab counts for a list. */
export function tabCounts(ts: Ticket[]): { open: number; closed: number } {
  let open = 0, closed = 0;
  for (const t of ts) if (isClosed(t)) closed++; else open++;
  return { open, closed };
}

/** "My work": open orders assigned to me, overdue then due today first, then the rest by due date. */
export function myWork(ts: Order[], meId: string, today: string): { order: Order; when: "overdue" | "today" | "later" | "none" }[] {
  const mine = ts.filter((o) => o.assignee?.id === meId && !isClosed(o));
  const when = (o: Order) => (isOverdue(o, today) ? "overdue" : isDueToday(o, today) ? "today" : o.due_on ? "later" : "none") as "overdue" | "today" | "later" | "none";
  const rank = { overdue: 0, today: 1, later: 2, none: 3 } as const;
  return mine.map((order) => ({ order, when: when(order) }))
    .sort((a, b) => rank[a.when] - rank[b.when] || PRIORITY_RANK[a.order.priority] - PRIORITY_RANK[b.order.priority] || (a.order.due_on ?? "9999").localeCompare(b.order.due_on ?? "9999"));
}

/* ---------- attachments ---------- */

export const IMAGE_RE = /^image\/(png|jpe?g|gif|webp|bmp)$/i;
export const isImage = (a: Pick<Attachment, "mime">) => IMAGE_RE.test(a.mime);

export function checkFile(f: { name: string; size: number }): { ok: true } | { ok: false; code: string; message: string } {
  if (f.size <= 0) return { ok: false, code: "TICKET_FILE_EMPTY", message: `${f.name} is empty.` };
  if (f.size > MAX_FILE_BYTES) return { ok: false, code: "TICKET_FILE_TOO_LARGE", message: `${f.name} is over 25 MB. Send a smaller file.` };
  return { ok: true };
}

export function sizeText(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${Math.round(bytes / 1024)} KB`;
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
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
  kind: TicketKind;
}

const clean = (s: string | null | undefined, max = 200) => { const t = (s ?? "").replace(/\s+/g, " ").trim(); return t ? t.slice(0, max) : null; };
const FROM = ["stop", "fault", "machine", "alarm", "fix_check", "ask_the_line"] as const;

/** Read a prefill from the link's query string. The link is built by the stop, alarm, fix check or Ask the line page.
 *  Nothing here invents a cause: it only carries one that was cited on the source (`cause` + `cause_source`). */
export function prefillFromQuery(q: URLSearchParams, machineName: (id: string) => string | null = () => null): Prefill {
  const from = q.get("from");
  const kind: SourceKind = (FROM as readonly string[]).includes(from ?? "") ? (from as SourceKind)
    : q.get("stop") ? "stop" : q.get("fault") ? "fault" : q.get("machine") ? "machine" : "manual";
  const machine = clean(q.get("machine"), 80);
  const fault = clean(q.get("fault"), 40);
  const stopId = clean(q.get("stop"), 80);
  const minutes = Number(q.get("minutes"));
  const cause = clean(q.get("cause"), 300);
  const causeSource = cause ? clean(q.get("cause_source"), 200) : null;
  const name = machine ? machineName(machine) : null;
  const id = kind === "stop" ? stopId : kind === "fault" || kind === "alarm" ? fault : clean(q.get("ref"), 80) ?? machine;
  const href = clean(q.get("back"), 200);
  const label = kind === "stop" ? `Stop${name ? ` on ${name}` : ""}${fault ? ` · ${fault}` : ""}`
    : kind === "fault" ? `Fault ${fault ?? ""}${name ? ` on ${name}` : ""}`.trim()
    : kind === "alarm" ? `Alarm ${fault ?? ""}${name ? ` on ${name}` : ""}`.trim()
    : kind === "fix_check" ? `Fix check${name ? ` on ${name}` : ""}`
    : kind === "ask_the_line" ? "Ask the line"
    : kind === "machine" ? name ?? "Machine" : "Created here";
  const safeHref = href && href.startsWith("/") && !href.startsWith("//") ? href : null;
  const title = clean(q.get("title"))
    ?? (kind === "fault" || kind === "alarm" || (kind === "stop" && fault) ? `${fault ? `${kind === "alarm" ? "Alarm" : "Fault"} ${fault}` : "Stop"}${name ? ` on ${name}` : ""}` : name ? `Work on ${name}` : "");
  const wanted = q.get("kind");
  return {
    machine_id: machine, source: { kind, id, label, href: safeHref }, fault_code: fault,
    stop_minutes: Number.isFinite(minutes) && minutes > 0 ? Math.round(minutes) : null, cause, cause_source: causeSource, title,
    kind: TICKET_KINDS.includes(wanted as TicketKind) ? (wanted as TicketKind) : kind === "fix_check" ? "controls_check" : "work_order",
  };
}

/** The href a stop, alarm, fix check, Ask the line answer or machine page uses for "New ticket". */
export function createHref(p: { from: "stop" | "fault" | "machine" | "alarm" | "fix_check" | "ask_the_line"; machine?: string | null; stop?: string | null; fault?: string | null;
  minutes?: number | null; cause?: string | null; causeSource?: string | null; back?: string | null; kind?: TicketKind; title?: string | null; ref?: string | null }): string {
  const q = new URLSearchParams({ from: p.from });
  if (p.machine) q.set("machine", p.machine);
  if (p.stop) q.set("stop", p.stop);
  if (p.fault) q.set("fault", p.fault);
  if (p.ref) q.set("ref", p.ref);
  if (p.minutes) q.set("minutes", String(Math.round(p.minutes)));
  if (p.cause) { q.set("cause", p.cause); if (p.causeSource) q.set("cause_source", p.causeSource); }
  if (p.back) q.set("back", p.back);
  if (p.kind) q.set("kind", p.kind);
  if (p.title) q.set("title", p.title);
  return `/tickets/new?${q.toString()}`;
}

/** Tickets made from one stop, fault or machine page (the back-link: the stop shows its ticket). */
export function ticketsForSource(ts: Order[], kind: OrderSource["kind"], id: string): Order[] {
  return ts.filter((o) => o.source.kind === kind && o.source.id === id);
}
export const ordersForSource = ticketsForSource;

/** Open tickets of one machine or line (the machine and line pages list them). */
export function openTicketsAt(ts: Ticket[], where: { machineId?: string; lineId?: string }, v: Viewer): Ticket[] {
  return ts.filter((t) => !isClosed(t) && canSee(t, v) && (where.machineId ? t.machine_id === where.machineId : where.lineId ? t.line_id === where.lineId : true));
}

/* ---------- saved filters ---------- */

export function addView(views: SavedView[], name: string, filters: Filters, id: string): SavedView[] {
  const n = name.trim().slice(0, 60);
  if (!n) return views;
  const rest = views.filter((v) => v.name.toLowerCase() !== n.toLowerCase());
  return [...rest, { id, name: n, filters: { ...filters } }];
}

export function readFilters(raw: unknown): Filters {
  const r = (raw && typeof raw === "object" ? raw : {}) as Record<string, unknown>;
  const s = (k: keyof Filters) => (typeof r[k] === "string" ? (r[k] as string) : "");
  const status = s("status"), priority = s("priority"), kind = s("kind");
  return {
    q: s("q").slice(0, 100), line: s("line"), machine: s("machine"), assignee: s("assignee"), owner: s("owner"), team: s("team"), label: s("label"),
    status: (STATUSES as readonly string[]).includes(status) ? status : "",
    priority: (PRIORITIES as readonly string[]).includes(priority) ? priority : "",
    kind: (TICKET_KINDS as readonly string[]).includes(kind) ? kind : "",
    overdue: r.overdue === true, mine: r.mine === true, following: r.following === true,
  };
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

/* ---------- export (the hand-off to the plant's CMMS) ---------- */

const COLS: [string, (o: Ticket) => unknown][] = [
  ["number", (o) => o.number], ["kind", (o) => KIND_LABEL[o.kind]], ["title", (o) => o.title], ["machine", (o) => o.machine_name], ["line", (o) => o.line_name],
  ["status", (o) => STATUS_LABEL[o.status]], ["priority", (o) => PRIORITY_LABEL[o.priority]], ["owner", (o) => o.owner.name],
  ["assignees", (o) => o.assignees.map((a) => a.name).join("; ")], ["team", (o) => o.team], ["labels", (o) => o.labels.join("; ")],
  ["due", (o) => o.due_on], ["created", (o) => o.created_at], ["created_by", (o) => o.created_by.name],
  ["fault_code", (o) => o.fault_code], ["stop_minutes", (o) => o.stop_minutes], ["cause", (o) => o.cause], ["cause_source", (o) => o.cause_source],
  ["from", (o) => o.source.label], ["closed_reason", (o) => (o.close_reason ? CLOSE_LABEL[o.close_reason] : "")],
];

function cell(v: unknown): string {
  let s = v == null ? "" : String(v);
  if (/^[=+\-@\t\r]/.test(s)) s = "'" + s; // spreadsheet formula injection
  return /[",\n\r]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
}

export function ticketsToCsv(ts: Ticket[]): string {
  const rows = [COLS.map(([h]) => h).join(",")];
  for (const o of ts) rows.push(COLS.map(([, f]) => cell(f(o))).join(","));
  return rows.join("\r\n") + "\r\n";
}
export const ordersToCsv = ticketsToCsv;
