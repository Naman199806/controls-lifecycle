"use client";
/**
 * Where tickets live in the browser demo (brief 195). The API tables and routes exist (db/migrations/0074, services/api
 * routes/tickets.py) but are wired by the lead (see docs/tickets.md), so until then tickets and each person's view
 * settings are kept in this browser (localStorage) behind one external-store hook: the list, the ticket page, My work
 * and a stop's linked tickets all agree. Offline demo mode starts with synthetic tickets. Older work orders saved by
 * brief 179 are migrated on first read (kind "Work order", history kept).
 * Read-only toward the plant's CMMS and PLCs: nothing here writes to either.
 */
import { useCallback, useMemo, useSyncExternalStore } from "react";
import { usePersona } from "@/features/personas/persona-provider";
import { listLines, listMachines, listPlants } from "@/features/plants/api";
import { useLoad } from "@/features/plants/use-load";
import { API_CONFIGURED } from "@/lib/api";
import {
  addView, applyBulk, buildTicket, canSee, dayOf, editComment, migrateOrder, noticesFor, readFilters, readViews, removeComment,
  TicketError, type Change, type NewTicket, type Notice,
} from "./logic";
import { attachRouting, routeNew } from "@/features/action-routing/actions";
import { loadRoutingConfig } from "@/features/teams/config-store";
import { useAuth } from "@/lib/auth/auth-provider";
import {
  actServer, createServer, editCommentServer, loadSamples, markNoticesRead, removeCommentServer, SERVER_MODE, useServerPeople, useServerState, useServerSync,
} from "./server-store";
import { DEMO_LINE_OWNERS, DEMO_MACHINE_OWNERS, ME, PEOPLE, seedNotices, seedTickets } from "./seed";
import { NO_FILTERS, type Filters, type Person, type SavedView, type SortKey, type Ticket, type Viewer } from "./types";

export { ME };
const TICKETS_KEY = "racklore.tickets.v1";
const OLD_ORDERS_KEY = "racklore.workorders.v1";
const NOTICES_KEY = "racklore.tickets.notices.v1";
const listeners = new Set<() => void>();
const memory = new Map<string, string>();

function read(key: string): string {
  if (SERVER_MODE) return ""; // signed in: nothing is kept in this browser except drafts
  try { return window.localStorage.getItem(key) ?? ""; } catch { return ""; }
}
function write(key: string, value: string) {
  if (SERVER_MODE) { memory.set(key, value); listeners.forEach((f) => f()); return; } // this visit only
  try { window.localStorage.setItem(key, value); memory.delete(key); } catch { /* private mode or full: the change lives until reload */ memory.set(key, value); }
  listeners.forEach((f) => f());
}
const get = (key: string) => memory.get(key) ?? read(key);

function subscribe(cb: () => void) {
  listeners.add(cb);
  window.addEventListener("storage", cb);
  return () => { listeners.delete(cb); window.removeEventListener("storage", cb); };
}

let seeded: string | null = null;
let seededNotices: string | null = null;
/** Stored tickets, else older work orders migrated, else the demo seed (offline) or nothing (API configured). */
function ticketsRaw(): string {
  const have = get(TICKETS_KEY);
  if (have) return have;
  if (seeded === null) {
    const old = get(OLD_ORDERS_KEY);
    let list: Ticket[] = [];
    if (old) { try { const v = JSON.parse(old); if (Array.isArray(v)) list = v.map((o, i) => migrateOrder(o, i)).filter((t): t is Ticket => !!t); } catch { /* unreadable: start clean */ } }
    else if (!API_CONFIGURED) { const cfg = loadRoutingConfig(); list = seedTickets(new Date()).map((t) => attachRouting(t, { by: ME, at: new Date(t.created_at), cfg, newId: uid })); }
    seeded = JSON.stringify(list);
  }
  return seeded;
}
function noticesRaw(): string {
  const have = get(NOTICES_KEY);
  if (have) return have;
  if (seededNotices === null) seededNotices = JSON.stringify(API_CONFIGURED ? [] : seedNotices(new Date()));
  return seededNotices;
}

const parse = <T,>(raw: string): T[] => { try { const v = JSON.parse(raw); return Array.isArray(v) ? v : []; } catch { return []; } };
const uid = () => (globalThis.crypto?.randomUUID?.() ?? `${Date.now()}-${Math.random().toString(16).slice(2)}`);
const allTickets = (): Ticket[] => parse<unknown>(ticketsRaw()).map((o, i) => migrateOrder(o, i)).filter((t): t is Ticket => !!t);
const saveTickets = (ts: Ticket[]) => write(TICKETS_KEY, JSON.stringify(ts));

/** Add in-app notices (newest first, at most 200 kept). Brief 200: routing and escalation tell people here. */
export function pushNotices(notes: Notice[]) {
  if (notes.length) write(NOTICES_KEY, JSON.stringify([...notes, ...parse<Notice>(noticesRaw())].slice(0, 200)));
}

/** One ticket changed by a routing action (take, hand back, escalate). Returns false when it is not here. */
export function mutateTicket(id: string, fn: (t: Ticket) => Ticket): boolean {
  const all = allTickets();
  if (!all.some((t) => t.id === id)) return false;
  saveTickets(all.map((t) => (t.id === id ? fn(t) : t)));
  return true;
}

/** Every ticket, unfiltered: for the escalation tick, which must see items the viewer may not open. */
export const readAllTickets = allTickets;

/** The person looking. Demo: one fixed id. Signed in: the real user, so comments and "mine" are per person. */
export function useMe(): Person {
  const { profile } = usePersona();
  const { user } = useAuth();
  if (SERVER_MODE && profile && ME.id !== profile.user_id) {
    const meta = user?.user_metadata as { full_name?: string; name?: string } | undefined;
    Object.assign(ME, { id: profile.user_id, name: meta?.full_name || meta?.name || user?.email?.split("@")[0] || "You" });
  }
  return ME;
}

/** Admins see restricted tickets. Unknown (offline, API key) counts as not admin: the safe side. */
export function useViewer(): Viewer {
  const { admin } = usePersona();
  return useMemo(() => ({ id: ME.id, name: ME.name, admin: admin === true }), [admin]);
}

/** Key for per-person settings (saved filters, sort): the signed-in user when known. */
function usePrefId(): string {
  const { profile } = usePersona();
  return profile?.user_id ?? "local";
}

/** Everyone a ticket can be given to or @mentioned: the crew plus me. */
export function usePeople(): Person[] {
  const me = useMe();
  // eslint-disable-next-line react-hooks/rules-of-hooks
  if (SERVER_MODE) return useServerPeople(me);
  return PEOPLE;
}

export interface ActResult { skipped: { id: string; message: string }[] }

export interface TicketApi {
  ready: boolean;
  /** Everything this person may open (restricted tickets of others are not here). */
  tickets: Ticket[];
  /** Legacy name: the fix check and My work read `orders`. */
  orders: Ticket[];
  /** One change on a set of tickets; every change records who and when. Rule breaks are reported, never thrown. */
  act: (ids: string[], change: Change) => ActResult;
  /** Demo: made at once. Signed in: made on the server (and routed there), so it answers later. */
  create: (n: NewTicket) => Ticket | Promise<Ticket>;
  /** The server's last refusal or failure, in words; empty when fine. Signed in only. */
  error?: string;
  /** Signed in: add a few labelled sample tickets to an empty plant. */
  loadSamples?: () => Promise<number>;
  editComment: (ticketId: string, entryId: string, text: string) => void;
  removeComment: (ticketId: string, entryId: string) => void;
}

function useServerTickets(): TicketApi {
  const me = useMe();
  const viewer = useViewer();
  useServerSync(me);
  const s = useServerState();
  const people = useServerPeople(me);
  const tickets = useMemo(() => s.tickets.filter((t) => canSee(t, viewer)), [s.tickets, viewer]);
  const act = useCallback((ids: string[], change: Change): ActResult => actServer(ids, change, me, people), [me, people]);
  const create = useCallback((n: NewTicket) => createServer(n, me), [me]);
  const editC = useCallback((ticketId: string, entryId: string, text: string) => { void editCommentServer(ticketId, entryId, text); }, []);
  const removeC = useCallback((ticketId: string, entryId: string) => { void removeCommentServer(ticketId, entryId); }, []);
  return { ready: s.ready, tickets, orders: tickets, act, create, editComment: editC, removeComment: removeC, error: s.error, loadSamples: () => loadSamples(me) };
}

/** SERVER_MODE is fixed for the whole page load, so one of the two is chosen once and the same hooks run every render. */
export const useTickets: () => TicketApi = SERVER_MODE ? useServerTickets : useLocalTickets;

function useLocalTickets(): TicketApi {
  const me = useMe();
  const viewer = useViewer();
  const raw = useSyncExternalStore(subscribe, ticketsRaw, () => "");
  const tickets = useMemo<Ticket[]>(() => {
    if (!raw) return [];
    return parse<unknown>(raw).map((o, i) => migrateOrder(o, i)).filter((t): t is Ticket => !!t && canSee(t, viewer));
  }, [raw, viewer]);

  const act = useCallback((ids: string[], change: Change): ActResult => {
    const at = new Date().toISOString();
    const before = allTickets();
    const res = applyBulk(before, new Set(ids), change, me, at, uid);
    const notes: Notice[] = [];
    res.tickets.forEach((t, i) => { if (t !== before[i]) notes.push(...noticesFor(before[i], t, change, me, at, uid)); });
    saveTickets(res.tickets);
    if (notes.length) write(NOTICES_KEY, JSON.stringify([...notes, ...parse<Notice>(noticesRaw())].slice(0, 200)));
    return { skipped: res.skipped };
  }, [me]);

  const create = useCallback((n: NewTicket): Ticket => {
    const all = allTickets();
    const at = new Date();
    const built = buildTicket(n, all, me, at.toISOString(), uid);
    // Brief 200: kind + machine + shift -> team -> person, with the reason on the ticket. A ticket made with a team already chosen keeps it.
    const t = built.team ? built : routeNew(built, { by: me, at, cfg: loadRoutingConfig(), newId: uid });
    saveTickets([t, ...all]);
    const target = t.routing?.target;
    if (target && target.id !== me.id) pushNotices([{ id: uid(), ticket_id: t.id, number: t.number, title: t.title, to: target.id, at: at.toISOString(), text: `New for you: ${t.routing?.reason ?? t.team}`, read: false }]);
    return t;
  }, [me]);

  const edit = useCallback((ticketId: string, entryId: string, text: string) => {
    const all = allTickets();
    saveTickets(all.map((t) => (t.id === ticketId ? editComment(t, entryId, text, me, new Date().toISOString()) : t)));
  }, [me]);
  const remove = useCallback((ticketId: string, entryId: string) => {
    const all = allTickets();
    saveTickets(all.map((t) => (t.id === ticketId ? removeComment(t, entryId, me, new Date().toISOString()) : t)));
  }, [me]);

  return { ready: raw !== "", tickets, orders: tickets, act, create, editComment: edit, removeComment: remove };
}

/** In-app notices for me: a new comment or status change on a ticket I follow. Email and Teams are a preview only:
 *  nothing is sent from the demo. */
export const useNotices: () => { notices: Notice[]; unread: number; markRead: (ticketId?: string) => void } = SERVER_MODE ? useServerNotices : useLocalNotices;

function useLocalNotices(): { notices: Notice[]; unread: number; markRead: (ticketId?: string) => void } {
  const raw = useSyncExternalStore(subscribe, noticesRaw, () => "");
  const notices = useMemo(() => parse<Notice>(raw).filter((n) => n.to === ME.id), [raw]);
  const markRead = useCallback((ticketId?: string) => {
    write(NOTICES_KEY, JSON.stringify(parse<Notice>(noticesRaw()).map((n) => (n.to === ME.id && (!ticketId || n.ticket_id === ticketId) ? { ...n, read: true } : n))));
  }, []);
  return { notices, unread: notices.filter((n) => !n.read).length, markRead };
}

function useServerNotices() {
  const me = useMe();
  const s = useServerState();
  const notices = useMemo(() => s.notices.map((n) => ({ ...n, to: me.id })), [s.notices, me.id]);
  const markRead = useCallback((ticketId?: string) => { void markNoticesRead(ticketId); }, []);
  return { notices, unread: notices.filter((n) => !n.read).length, markRead };
}

export { TicketError };

/* ---------- per-person view settings ---------- */

/** The filters you last used, kept per person so they are still there tomorrow. */
export function useFilters(): [Filters, (f: Filters) => void] {
  const key = `racklore.tickets.filters.${usePrefId()}`;
  const raw = useSyncExternalStore(subscribe, () => get(key), () => "");
  const filters = useMemo(() => { try { return raw ? readFilters(JSON.parse(raw)) : NO_FILTERS; } catch { return NO_FILTERS; } }, [raw]);
  return [filters, (f) => write(key, JSON.stringify(f))];
}

export function useSort(): [SortKey, (s: SortKey) => void] {
  const key = `racklore.tickets.sort.${usePrefId()}`;
  const raw = useSyncExternalStore(subscribe, () => get(key), () => "");
  const ok: SortKey[] = ["smart", "newest", "oldest", "updated", "priority", "due"];
  return [(ok as string[]).includes(raw) ? (raw as SortKey) : "smart", (s) => write(key, s)];
}

export function useSavedViews(): { views: SavedView[]; save: (name: string, f: Filters) => void; remove: (id: string) => void } {
  const key = `racklore.tickets.views.${usePrefId()}`;
  const raw = useSyncExternalStore(subscribe, () => get(key), () => "");
  const views = useMemo(() => { try { return raw ? readViews(JSON.parse(raw)) : []; } catch { return []; } }, [raw]);
  return {
    views,
    save: (name, f) => write(key, JSON.stringify(addView(views, name, f, uid()))),
    remove: (id) => write(key, JSON.stringify(views.filter((v) => v.id !== id))),
  };
}

/* ---------- the plant's lines and machines (for filters and the create form) ---------- */

export interface Place { machine_id: string; machine: string; line_id: string; line: string }

export function usePlaces() {
  return useLoad<Place[]>(async () => {
    const plants = await listPlants();
    const lines = (await Promise.all(plants.slice(0, 5).map((p) => listLines(p.id).catch(() => [])))).flat().slice(0, 40);
    const out = await Promise.all(lines.map(async (l) => (await listMachines(l.id).catch(() => [])).map((m) => ({ machine_id: m.id, machine: m.name, line_id: l.id, line: l.name }))));
    return out.flat();
  }, []);
}

/** Who owns a machine, else its line (demo plant only; with the API this comes from line members, brief 200). */
export function ownerFor(machineId: string | null, lineId: string | null): Person | null {
  if (API_CONFIGURED) return null;
  return (machineId && DEMO_MACHINE_OWNERS[machineId]) || (lineId && DEMO_LINE_OWNERS[lineId]) || null;
}

const noopSubscribe = () => () => {};
/** Today's plant day (YYYY-MM-DD). Empty during the server render so a page never freezes a date at build time. */
export function useToday(): string {
  return useSyncExternalStore(noopSubscribe, () => dayOf(new Date()), () => "");
}

/** The time now, to the minute (0 during the server render). For ages and the comment edit window. */
export function useNowMs(): number {
  return useSyncExternalStore(noopSubscribe, () => Math.floor(Date.now() / 60000) * 60000, () => 0);
}
