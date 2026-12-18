"use client";
/**
 * Tickets saved on the server (brief 203). With the API configured (signed in) this is the only place tickets live:
 * every read and write goes through the API, so two people in a plant see the same ticket. Nothing is written to
 * localStorage or sessionStorage here. Demo mode (no API) keeps using store.ts's in-browser tickets, labelled sample.
 *
 * The screens read a cache held here (one external store). A change shows at once (the same `applyChange` rule the
 * server runs), is sent to the API, and the server's answer replaces what was shown; if the server refuses, the screen
 * goes back to the server's version and says why. The list refreshes every 20 seconds so another person's comment,
 * status or file shows up without a reload.
 */
import { useCallback, useEffect, useMemo, useSyncExternalStore } from "react";
import { listLines, listMachines, listPlants } from "@/features/plants/api";
import { api, API_CONFIGURED, ApiError } from "@/lib/api";
import { changeLog } from "@/lib/api/optimistic";
import { refusalText, restoreTicket } from "./rollback";
import { applyBulk, noticesFor, type Change, type NewTicket, type Notice } from "./logic";
import {
  callsFor, loadOrder, mergeRows, newTicketBody, ticketFromApi, uploadIdFor, withUploadRetry, type ApiTicket, type Call, type Names,
} from "./server-map";
import type { Attachment, Person, Ticket } from "./types";

/** One switch, two modes: the API is configured (signed in) -> the server; otherwise the in-browser demo. */
export const SERVER_MODE = API_CONFIGURED;
const REFRESH_MS = 20_000;
const MAX_PAGES = 5;

interface State { ready: boolean; plantId: string | null; tickets: Ticket[]; notices: Notice[]; error: string; names: Names }
const NO_NAMES: Names = { machine: () => null, line: () => null };
let state: State = { ready: false, plantId: null, tickets: [], notices: [], error: "", names: NO_NAMES };
const listeners = new Set<() => void>();
const set = (patch: Partial<State>) => { state = { ...state, ...patch }; listeners.forEach((f) => f()); };
export const subscribeServer = (cb: () => void) => { listeners.add(cb); return () => { listeners.delete(cb); }; };
export const serverState = () => state;

const uid = () => globalThis.crypto?.randomUUID?.() ?? `${Date.now()}-${Math.random().toString(16).slice(2)}`;
const wait = (ms: number) => new Promise<void>((r) => setTimeout(r, ms));
const message = (e: unknown) => (e instanceof ApiError ? e.message : e instanceof Error ? e.message : "That did not work.");

export async function plant(): Promise<string | null> {
  if (state.plantId) return state.plantId;
  const first = (await listPlants())[0];
  if (first) set({ plantId: first.id });
  return first?.id ?? null;
}

/** Loads answer in any order: see `loadOrder`. Keys are ticket ids, plus LIST for the list. */
const order = loadOrder();
const LIST = "list";
/** Which change to a ticket is the newest, so a refused older one does not undo a newer one (brief 260). */
const changes = changeLog();

/** Machine and line names for the rows (the API sends ids). Loaded once, in the background. */
let namesLoading = false;
async function loadNames(plantId: string) {
  if (namesLoading) return;
  namesLoading = true;
  try {
    const lines = await listLines(plantId);
    const machines = new Map<string, string>();
    const lineNames = new Map(lines.map((l) => [l.id, l.name]));
    await Promise.all(lines.slice(0, 40).map(async (l) => { for (const m of await listMachines(l.id).catch(() => [])) machines.set(m.id, m.name); }));
    set({ names: { machine: (id) => machines.get(id) ?? null, line: (id) => lineNames.get(id) ?? null } });
    set({ tickets: state.tickets.map((t) => ({ ...t, machine_name: t.machine_id ? machines.get(t.machine_id) ?? t.machine_name : null, line_name: t.line_id ? lineNames.get(t.line_id) ?? t.line_name : null })) });
  } catch { /* names are a nicety: the ticket still reads without them */ }
}

export async function reload(me?: Person): Promise<void> {
  const started = order.start();
  const changedSince = (id: string) => order.newer(id, started);
  const plantId = await plant();
  if (!plantId) { set({ ready: true, tickets: [] }); return; }
  try {
    const rows: ApiTicket[] = [];
    let cursor: string | undefined;
    for (let page = 0; page < MAX_PAGES; page++) {
      const r = await api.get<{ items: ApiTicket[]; next_cursor: string | null }>(`/plants/${encodeURIComponent(plantId)}/tickets`, { query: { limit: 200, cursor } });
      rows.push(...r.items);
      if (!r.next_cursor) break;
      // brief 220: on first open, show the newest page at once instead of waiting for all of them
      if (!state.ready) set({ ready: true, tickets: mergeRows(state.tickets, rows.map((a) => ticketFromApi(a, state.names)), changedSince) });
      cursor = r.next_cursor;
    }
    const n = await api.get<{ id: string; ticket_id: string; code: string; title: string; text: string; created_at: string; read_at: string | null }[]>("/ticket-notices", { query: { limit: 100 } }).catch(() => []);
    if (!order.apply(LIST, started)) return; // a list asked for later is already on screen
    const tickets = mergeRows(state.tickets, rows.map((a) => ticketFromApi(a, state.names)), changedSince);
    set({ ready: true, error: "", tickets, notices: n.map((x) => ({ id: x.id, ticket_id: x.ticket_id, number: x.code, title: x.title, to: me?.id ?? "", at: x.created_at, text: x.text, read: !!x.read_at })) });
    void loadNames(plantId);
  } catch (e) { set({ ready: true, error: message(e) }); }
}

/** Open one ticket: its timeline, files, links and followers. */
export async function loadTicket(id: string): Promise<void> {
  const started = order.start();
  try {
    const a = await api.get<ApiTicket>(`/tickets/${encodeURIComponent(id)}`);
    if (order.apply(id, started)) put(ticketFromApi(a, state.names));
  } catch (e) {
    if (!order.apply(id, started)) return;
    if (e instanceof ApiError && e.status === 404) set({ tickets: state.tickets.filter((t) => t.id !== id) }); // gone, or restricted to someone else
    else set({ error: message(e) });
  }
}

function put(t: Ticket) {
  const i = state.tickets.findIndex((x) => x.id === t.id);
  set({ tickets: i < 0 ? [t, ...state.tickets] : state.tickets.map((x) => (x.id === t.id ? t : x)) });
}

async function send(c: Call): Promise<ApiTicket | undefined> {
  const o = { body: c.body, query: c.query };
  const path = c.path;
  if (c.method === "POST") return api.post<ApiTicket>(path, o);
  if (c.method === "PUT") return api.put<ApiTicket>(path, o);
  if (c.method === "PATCH") return api.patch<ApiTicket>(path, o);
  return api.delete<ApiTicket>(path, o);
}

/** One file to a ticket, sent again with the same upload id if the connection drops: the server keeps one copy. */
export async function uploadFile(ticketId: string, a: Attachment, me: Person): Promise<{ detail: ApiTicket; added: string | null }> {
  if (!a.file) throw new Error("This file is only a name here; pick it again to send it.");
  const known = new Set(state.tickets.find((t) => t.id === ticketId)?.attachments.map((x) => x.id) ?? []);
  const file = a.file;
  const detail = await withUploadRetry(
    () => api.post<ApiTicket>(`/tickets/${encodeURIComponent(ticketId)}/files`, { query: { name: a.name, your_name: me.name, upload_id: uploadIdFor(a) }, raw: { body: file, type: a.mime }, timeoutMs: 120_000 }),
    wait);
  // The file we just sent: same name, newest first. Our own list may still hold only local ids (not refreshed from the
  // server yet), so "the first one we don't know" could be an older file and the comment would link the wrong one.
  const sameName = (detail.attachments ?? []).filter((x) => x.name === a.name && !known.has(x.id));
  const newest = sameName.sort((x, y) => (y.created_at ?? "").localeCompare(x.created_at ?? "") || (y.id < x.id ? -1 : 1))[0];
  return { detail, added: newest?.id ?? null };
}

/** The ticket's own timeline gets the server's version after a change. */
async function finish(id: string) { await loadTicket(id); }

export interface ServerActResult { skipped: { id: string; message: string }[] }

export function actServer(ids: string[], change: Change, me: Person, people: Person[]): ServerActResult {
  const at = new Date().toISOString();
  const before = state.tickets;
  const res = applyBulk(before, new Set(ids), change, me, at, uid);
  const changed = res.tickets.filter((t, i) => t !== before[i]);
  set({ tickets: res.tickets, error: "" });
  for (const t of changed) order.apply(t.id, order.start()); // answers asked for before this change no longer apply
  const notes: Notice[] = [];
  res.tickets.forEach((t, i) => { if (t !== before[i]) notes.push(...noticesFor(before[i], t, change, me, at, uid)); });
  void (async () => {
    for (const t of changed) {
      const token = changes.begin(t.id);
      try {
        const files = change.kind === "comment" ? change.attachments ?? [] : change.kind === "attach" ? change.attachments : [];
        const fileIds: string[] = [];
        for (const f of files) { const up = await uploadFile(t.id, f, me); if (up.added) fileIds.push(up.added); }
        for (const call of callsFor(change.kind === "comment" ? { ...change, people: change.people ?? people } : change, t, me, fileIds)) await send(call);
        changes.done(token);
        await finish(t.id);
      } catch (e) {
        // Put the ticket back to what it was at once, say why, then take the server's version.
        const undone = changes.isLatest(token);
        set({ tickets: restoreTicket(state.tickets, before, t.id, undone), error: refusalText(message(e), t.number, undone) });
        changes.done(token);
        await loadTicket(t.id);
      }
    }
  })();
  return { skipped: res.skipped };
}

export async function createServer(n: NewTicket, me: Person): Promise<Ticket> {
  const plantId = await plant();
  if (!plantId) throw new Error("There is no plant to put this ticket in yet. Add a plant first.");
  const made = await api.post<ApiTicket>(`/plants/${encodeURIComponent(plantId)}/tickets`, { body: newTicketBody(n, me) });
  for (const f of n.attachments ?? []) { try { await uploadFile(made.id, f, me); } catch (e) { set({ error: `The ticket was made, but ${f.name} did not upload: ${message(e)}` }); } }
  const full = await api.get<ApiTicket>(`/tickets/${encodeURIComponent(made.id)}`);
  const t = ticketFromApi(full, state.names);
  order.apply(t.id, order.start());
  put(t);
  return t;
}

export async function editCommentServer(ticketId: string, entryId: string, text: string): Promise<void> {
  try { await api.patch(`/ticket-comments/${encodeURIComponent(entryId)}`, { body: { text } }); } catch (e) { set({ error: message(e) }); }
  await loadTicket(ticketId);
}
export async function removeCommentServer(ticketId: string, entryId: string): Promise<void> {
  try { await api.delete(`/ticket-comments/${encodeURIComponent(entryId)}`); } catch (e) { set({ error: message(e) }); }
  await loadTicket(ticketId);
}
export async function removeFileServer(ticketId: string, attachmentId: string, me: Person): Promise<void> {
  try { await api.delete(`/ticket-attachments/${encodeURIComponent(attachmentId)}`, { query: { your_name: me.name } }); } catch (e) { set({ error: message(e) }); }
  await loadTicket(ticketId);
}

/** "Load sample tickets" for a plant that starts empty. Sample tickets are labelled sample. */
export async function loadSamples(me: Person): Promise<number> {
  const plantId = await plant();
  if (!plantId) return 0;
  const made = await api.post<ApiTicket[]>(`/plants/${encodeURIComponent(plantId)}/tickets/samples`, { body: { your_name: me.name } });
  await reload(me);
  return made.length;
}

export async function markNoticesRead(ticketId?: string): Promise<void> {
  set({ notices: state.notices.map((n) => (!ticketId || n.ticket_id === ticketId ? { ...n, read: true } : n)) });
  try { await api.post("/ticket-notices/read", { body: { ticket_id: ticketId ?? null } }); } catch { /* the next refresh brings the server's view */ }
}

/** A short-lived link to a file's bytes (5 minutes) or its phone-size copy. Never kept: asked for each time it is shown. */
export async function fileUrl(attachmentId: string, preview: boolean): Promise<string> {
  const l = await api.get<{ url: string }>(`/ticket-attachments/${encodeURIComponent(attachmentId)}/link`, { query: { preview } });
  return `${(process.env.NEXT_PUBLIC_INGEST_URL ?? "").replace(/\/$/, "")}${l.url}`;
}

/* ---------- hooks ---------- */

/** Keeps the cache fresh while a screen is open. */
export function useServerSync(me: Person, openId?: string): void {
  useEffect(() => {
    if (!SERVER_MODE) return;
    void reload(me).then(() => (openId ? loadTicket(openId) : undefined));
    const timer = window.setInterval(() => { if (!document.hidden) void reload(me).then(() => (openId ? loadTicket(openId) : undefined)); }, REFRESH_MS);
    return () => window.clearInterval(timer);
  }, [me.id, openId]); // eslint-disable-line react-hooks/exhaustive-deps -- `me` is a stable object whose id is the key
}

export function useServerState(): State {
  return useSyncExternalStore(subscribeServer, serverState, serverState);
}

/** Everyone a ticket can be given to or @mentioned: the people already on this plant's tickets and teams, plus me. */
export function peopleFrom(tickets: Ticket[], me: Person): Person[] {
  const seen = new Map<string, Person>([[me.id, me]]);
  const add = (p: Person | null | undefined) => { if (p?.id && p.name && !seen.has(p.id)) seen.set(p.id, p); };
  for (const t of tickets) { add(t.owner); t.assignees.forEach(add); t.followers.forEach(add); t.activity.forEach((a) => add(a.by)); add(t.routing?.target); }
  return [...seen.values()].sort((a, b) => a.name.localeCompare(b.name));
}

export function useServerPeople(me: Person): Person[] {
  const { tickets } = useServerState();
  return useMemo(() => peopleFrom(tickets, me), [tickets, me]);
}

export const useServerActions = (me: Person, people: Person[]) => ({
  act: useCallback((ids: string[], c: Change) => actServer(ids, c, me, people), [me, people]),
});
