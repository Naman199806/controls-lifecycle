/**
 * Tickets saved on the server (brief 203): the pure part. API rows <-> the shapes the screens use, and one `Change`
 * turned into the API calls that make it real. No network, no React, no storage: unit-tested in server-map.test.ts.
 *
 * The rules (waiting needs a reason, the 15-minute delete window, restricted visibility) are decided by the server.
 * The screens still run `applyChange` first, so a person sees the result at once and a rule break reads the same
 * in both modes; the server's answer then replaces what was shown.
 */
import { normalizeStatus, type Change, type NewTicket } from "./logic";
import type { TicketRouting } from "../action-routing/types";
import type { Activity, Attachment, EntryType, Person, Ticket, TicketKind, TicketLink } from "./types";

export interface ApiPerson { user_id: string; name: string }
export interface ApiEvent {
  id: string; kind: string; text: string; body: string | null; by_name: string; by_id?: string | null; at: string;
  edited_at: string | null; struck_at: string | null; attachment_ids: string[];
}
export interface ApiAttachment {
  id: string; event_id: string | null; name: string; mime: string; size_bytes: number; sample: boolean; has_preview: boolean;
  created_by_name: string; created_at: string;
}
export interface ApiLink { id: string; kind: TicketLink["kind"]; target: TicketLink["target"]; ref: string; label: string; href: string | null }
export interface ApiTicket {
  id: string; plant_id: string; number: number; code: string; title: string; description: string; kind: TicketKind; status: Ticket["status"];
  priority: Ticket["priority"]; owner: ApiPerson; assignees: ApiPerson[]; team: string; labels: string[]; line_id: string | null;
  machine_id: string | null; due_on: string | null; restricted: boolean; wait_reason: Ticket["wait_reason"]; close_reason: Ticket["close_reason"];
  duplicate_of: string | null; source: { kind?: string; id?: string | null; label?: string | null; href?: string | null };
  fault_code: string | null; stop_minutes: number | null; cause: string | null; cause_source: string | null; parts_note: string;
  project_id: string | null; created_by_name: string; created_at: string; updated_at: string; comment_count: number; attachment_count: number;
  team_id?: string | null; routing?: Record<string, unknown> | null;
  signoffs?: { id: string; team_id: string; team_name: string; label: string; requested_at: string; requested_by_id: string | null; requested_by_name: string;
    done_at: string | null; done_by_id: string | null; done_by_name: string | null }[];
  events?: ApiEvent[]; attachments?: ApiAttachment[]; links?: ApiLink[]; followers?: ApiPerson[];
}

export const person = (p: ApiPerson): Person => ({ id: p.user_id, name: p.name });
export const apiPerson = (p: Person): ApiPerson => ({ user_id: p.id, name: p.name });

const ENTRY: Record<string, EntryType> = {
  created: "created", comment: "comment", status: "status", assign: "assign", owner: "owner", field: "field", link: "link",
  attachment: "attachment", system: "system",
};

export function activityFromApi(e: ApiEvent): Activity {
  return {
    id: e.id, at: e.at, by: { id: e.by_id ?? "", name: e.by_name }, text: e.text, note: e.body, type: ENTRY[e.kind] ?? "field",
    edited_at: e.edited_at, struck_at: e.struck_at, attachment_ids: e.attachment_ids?.length ? e.attachment_ids : undefined,
  };
}

export function attachmentFromApi(a: ApiAttachment): Attachment {
  // The picture itself is fetched on demand through a short-lived link (see server-store `fileUrl`); never kept here.
  return { id: a.id, name: a.name, mime: a.mime, size: a.size_bytes, at: a.created_at, by: { id: "", name: a.created_by_name }, preview: null, sample: a.sample, remote: true };
}

const pairToPerson = (v: unknown): Person | null => (Array.isArray(v) && v[0] ? { id: String(v[0]), name: String(v[1] ?? "") } : null);

/** What the server stored about routing (arrays for people) as the screens read it. */
export function routingFromApi(r: Record<string, unknown> | null | undefined, signoffs: TicketRouting["signoffs"] = []): TicketRouting | null {
  if (!r || !r.team_id) return null;
  const x = r as unknown as StoredRouting;
  const str = (v: unknown): string | null => (typeof v === "string" && v ? v : null);
  return {
    team_id: String(x.team_id), team_name: x.team_name ?? "", rule_id: str(x.rule_id), reason: x.reason ?? "", routed_at: x.routed_at ?? "",
    shift_id: str(x.shift_id), offered_at: x.offered_at ?? x.routed_at ?? "", origin: pairToPerson(x.origin), target: pairToPerson(x.target),
    target_role: x.target_role ?? null, accepted_by: pairToPerson(x.accepted_by), accepted_at: str(x.accepted_at),
    declined: Array.isArray(x.declined) ? x.declined.map(String) : [], escalation_level: Number(x.escalation_level ?? 0),
    escalations: Array.isArray(x.escalations) ? x.escalations.map((e) => ({ level: Number(e.level), at: String(e.at), to: pairToPerson(e.to), role: e.role })) : [],
    signoffs, return_to: x.return_to ?? null,
  };
}

/** Routing as the server stores it (people are [id, name] pairs). */
interface StoredRouting {
  team_id: string; team_name?: string; rule_id?: string | null; reason?: string; routed_at?: string; shift_id?: string | null; offered_at?: string;
  origin?: unknown; target?: unknown; target_role?: TicketRouting["target_role"]; accepted_by?: unknown; accepted_at?: string | null; declined?: unknown[];
  escalation_level?: number; escalations?: { level: number; at: string; to: unknown; role: "backup" | "lead" | "line_owner" }[]; return_to?: TicketRouting["return_to"];
}

export interface Names { machine: (id: string) => string | null; line: (id: string) => string | null }
const NO_NAMES: Names = { machine: () => null, line: () => null };

/** One API ticket as the screens' `Ticket`. A list row has no timeline yet: `activity` is empty until the ticket is opened. */
export function ticketFromApi(a: ApiTicket, names: Names = NO_NAMES): Ticket {
  const owner = person(a.owner);
  const assignees = a.assignees.map(person);
  const src = a.source ?? {};
  return {
    id: a.id, number: a.code, title: a.title, machine_id: a.machine_id, machine_name: a.machine_id ? names.machine(a.machine_id) : null,
    line_id: a.line_id, line_name: a.line_id ? names.line(a.line_id) : null, status: a.status, priority: a.priority, assignee: assignees[0] ?? null,
    due_on: a.due_on, created_at: a.created_at, created_by: { id: "", name: a.created_by_name }, updated_at: a.updated_at,
    source: { kind: (src.kind as Ticket["source"]["kind"]) ?? "manual", id: src.id ?? null, label: src.label ?? "Created here", href: src.href ?? null },
    fault_code: a.fault_code, stop_minutes: a.stop_minutes, cause: a.cause, cause_source: a.cause_source,
    activity: (a.events ?? []).map(activityFromApi), kind: a.kind, description: a.description, owner, assignees, team: a.team, labels: a.labels,
    links: (a.links ?? []).map((l) => ({ id: l.id, kind: l.kind, target: l.target, ref: l.ref, label: l.label, href: l.href })),
    attachments: (a.attachments ?? []).map(attachmentFromApi), restricted: a.restricted, wait_reason: a.wait_reason, close_reason: a.close_reason,
    duplicate_of: a.duplicate_of, followers: (a.followers ?? []).map(person), project: a.project_id, parts_note: a.parts_note,
    routing: routingFromApi(a.routing, (a.signoffs ?? []).map((s) => ({
      id: s.id, team_id: s.team_id, team_name: s.team_name, label: s.label, requested_at: s.requested_at,
      requested_by: { id: s.requested_by_id ?? "", name: s.requested_by_name }, done_at: s.done_at,
      done_by: s.done_at ? { id: s.done_by_id ?? "", name: s.done_by_name ?? "" } : null,
    }))),
  };
}

/**
 * Keep what a list row cannot carry (timeline, files, links, followers, sign-offs) when a list row replaces a detail.
 * Also when the row is newer: an empty timeline is never the newer truth, and the next open of the ticket refreshes it.
 */
export function mergeList(prev: Ticket | undefined, next: Ticket): Ticket {
  if (!prev || !prev.activity.length) return next;
  const routing = next.routing ? { ...next.routing, signoffs: prev.routing?.signoffs ?? next.routing.signoffs } : prev.routing;
  return { ...next, activity: prev.activity, attachments: prev.attachments, links: prev.links, followers: prev.followers, routing };
}

/* ---------- answers that arrive out of order (brief 235) ---------- */

/**
 * Every load takes a number when it STARTS. An answer is only shown if nothing that started later (another load, or a
 * change made on this screen) has been applied for the same key, so a slow answer never overwrites a newer one.
 */
export function loadOrder() {
  let last = 0;
  const applied = new Map<string, number>();
  const newer = (key: string, n: number) => (applied.get(key) ?? 0) > n;
  return {
    start: () => ++last,
    newer,
    /** False when the answer of load `n` is stale; otherwise remembers it as the newest one shown. */
    apply(key: string, n: number): boolean {
      if (newer(key, n)) return false;
      applied.set(key, n);
      return true;
    },
  };
}

/**
 * A list answer laid over what is on screen NOW (not over what was there when it was asked for). `changedSince` says a
 * ticket was loaded or changed after the list was asked for: what is on screen for it stays.
 */
export function mergeRows(current: Ticket[], rows: Ticket[], changedSince: (id: string) => boolean): Ticket[] {
  const now = new Map(current.map((t) => [t.id, t]));
  const listed = new Set(rows.map((t) => t.id));
  const made = current.filter((t) => !listed.has(t.id) && changedSince(t.id)); // made or first opened while the list was on its way
  return [...made, ...rows.flatMap((r) => (changedSince(r.id) ? now.get(r.id) ?? [] : mergeList(now.get(r.id), r)))];
}

/* ---------- a Change as API calls ---------- */

export interface Call { method: "POST" | "PUT" | "PATCH" | "DELETE"; path: string; body?: Record<string, unknown>; query?: Record<string, string> }

/**
 * The calls that make one change real. `fileIds` are the server ids of files already uploaded for a comment.
 * Changes that only exist on the screen (an empty note) make no call.
 */
export function callsFor(c: Change, t: Pick<Ticket, "id">, me: Person, fileIds: string[] = []): Call[] {
  const base = `/tickets/${encodeURIComponent(t.id)}`;
  const by = { your_name: me.name };
  const patch = (fields: Record<string, unknown>): Call[] => [{ method: "PATCH", path: base, body: { ...by, ...fields } }];
  switch (c.kind) {
    case "assign": return [{ method: "PUT", path: `${base}/assignees`, body: { ...by, assignees: c.to ? [apiPerson(c.to)] : [] } }];
    case "assignees": return [{ method: "PUT", path: `${base}/assignees`, body: { ...by, assignees: c.to.map(apiPerson) } }];
    case "owner": return [{ method: "PUT", path: `${base}/owner`, body: { ...by, owner: apiPerson(c.to) } }];
    case "status": {
      const status = normalizeStatus(c.to);
      return [{ method: "POST", path: `${base}/status`, body: {
        ...by, status, wait_reason: status === "waiting" ? (c.wait_reason ?? (c.to === "waiting_parts" ? "parts" : null)) : null,
        close_reason: status === "done" ? (c.close_reason ?? "fixed") : null, duplicate_of: status === "done" && c.close_reason === "duplicate" ? c.duplicate_of ?? null : null,
      } }];
    }
    case "due": return patch(c.to ? { due_on: c.to } : { clear_due: true });
    case "priority": return patch({ priority: c.to });
    case "ticket_kind": return patch({ kind: c.to });
    case "team": return patch({ team: c.to });
    case "labels": return patch({ labels: c.to });
    case "place": return patch({ line_id: c.line_id, machine_id: c.machine_id });
    case "restricted": return patch({ restricted: c.to });
    case "title": return patch({ title: c.to });
    case "description": return patch({ description: c.to });
    case "parts": return patch({ parts_note: c.to });
    case "note": return c.text.trim() ? [{ method: "POST", path: `${base}/comments`, body: { ...by, text: c.text.trim() } }] : [];
    case "comment":
      return c.text.trim() || fileIds.length
        ? [{ method: "POST", path: `${base}/comments`, body: { ...by, text: c.text.trim(), attachment_ids: fileIds, people: (c.people ?? []).map(apiPerson) } }]
        : [];
    case "link": return [{ method: "POST", path: `${base}/links`, body: { ...by, kind: c.link.kind, target: c.link.target, ref: c.link.ref, label: c.link.label, href: c.link.href } }];
    case "unlink": return [{ method: "DELETE", path: `${base}/links/${encodeURIComponent(c.id)}`, query: { your_name: me.name } }];
    case "attach": return []; // files go up one by one (uploadFile), not as a JSON call
    case "follow": return [{ method: "PUT", path: `${base}/following`, body: { ...by, follow: c.on } }];
  }
}

/** The JSON for POST /plants/{id}/tickets. The server routes it (team, person, reason) when none is chosen. */
export function newTicketBody(n: NewTicket, me: Person): Record<string, unknown> {
  const owner = n.owner ?? me;
  return {
    title: n.title.trim(), your_name: me.name, owner: apiPerson(owner), description: n.description ?? "", kind: n.kind ?? "work_order",
    priority: n.priority ?? "normal", assignees: (n.assignees ?? []).map(apiPerson), team: n.team ?? "", labels: n.labels ?? [],
    line_id: n.line_id ?? null, machine_id: n.machine_id ?? null, due_on: n.due_on ?? null, restricted: n.restricted ?? false,
    source: { kind: n.source?.kind ?? "manual", id: n.source?.id ?? null, label: n.source?.label ?? null, href: n.source?.href ?? null },
    fault_code: n.fault_code ?? null, stop_minutes: n.stop_minutes ?? null, cause: n.cause ?? null, cause_source: n.cause ? n.cause_source ?? null : null,
    auto_route: true,
  };
}

/* ---------- uploads that survive a dropped connection ---------- */

/** One id per file, made once: every resend carries it, so the server stores the file once. */
export const uploadIdFor = (a: Pick<Attachment, "id">): string => `up-${a.id}`.slice(0, 80).padEnd(8, "0");

export const RETRY_DELAYS_MS = [1000, 3000, 8000, 20000];

/** Should a failed upload be sent again? Lost connections, timeouts and server hiccups yes; a refusal (too big, no access) no. */
export function shouldRetry(status: number, code: string): boolean {
  if (status === 0) return code !== "CLIENT_NOT_CONFIGURED";
  return status === 408 || status === 429 || status >= 500;
}

/** Send with retries. `send` throws an error with `.status` and `.code` (an ApiError). Returns after the first success. */
export async function withUploadRetry<T>(send: () => Promise<T>, wait: (ms: number) => Promise<void>, delays: number[] = RETRY_DELAYS_MS): Promise<T> {
  for (let i = 0; ; i++) {
    try { return await send(); }
    catch (e) {
      const err = e as { status?: number; code?: string };
      if (i >= delays.length || !shouldRetry(err.status ?? 0, err.code ?? "")) throw e;
      await wait(delays[i]);
    }
  }
}
