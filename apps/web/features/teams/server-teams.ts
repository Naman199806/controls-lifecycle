"use client";
/**
 * Teams, routing and links saved on the server (brief 203). Signed in, the plant's teams, rules, machine owners and
 * escalation settings live in the database, so everyone sees one setup; the shift board and guest links are served with
 * per-plant tokens that an admin can revoke at once. Nothing is written to localStorage here.
 *
 * An admin edits a copy; `update` shows it at once, saves the difference through the API (teams, then rules, owners and
 * settings) and then shows what the server kept. A refusal (not an admin, a rule that names a missing team) is shown in
 * words and the screen goes back to the server's version.
 */
import { useCallback, useEffect, useSyncExternalStore } from "react";
import { api, ApiError } from "@/lib/api";
import type { RoutingConfig } from "../action-routing/types";
import type { HandOff } from "../action-routing/actions";
import { ME } from "../tickets/seed";
import { loadTicket, plant } from "../tickets/server-store";
import type { Person, Ticket } from "../tickets/types";
import type { AccessLink } from "./logic";
import { configFromApi, groupBoard, linkFromApi, mapTeamIds, stepsFor, type ApiLink, type ApiRouting, type BoardItem } from "./server-map";
import { useMayRead } from "@/features/access/may-read";

interface State { ready: boolean; cfg: RoutingConfig | null; links: AccessLink[]; error: string }
let state: State = { ready: false, cfg: null, links: [], error: "" };
const listeners = new Set<() => void>();
const set = (p: Partial<State>) => { state = { ...state, ...p }; listeners.forEach((f) => f()); };
const subscribe = (cb: () => void) => { listeners.add(cb); return () => { listeners.delete(cb); }; };
const snap = () => state;
const message = (e: unknown) => (e instanceof ApiError ? e.message : e instanceof Error ? e.message : "That did not work.");
const enc = encodeURIComponent;

let askLinks = false;

export async function loadSetup(): Promise<void> {
  const p = await plant();
  if (!p) { set({ ready: true }); return; }
  try {
    const [a, links] = await Promise.all([
      api.get<ApiRouting>(`/plants/${enc(p)}/routing`),
      askLinks ? api.get<ApiLink[]>(`/plants/${enc(p)}/access-links`).catch(() => [] as ApiLink[]) : Promise.resolve([] as ApiLink[]),
    ]);
    set({ ready: true, cfg: configFromApi(a, ME), links: links.map((l) => linkFromApi(l)), error: "" });
  } catch (e) { set({ ready: true, error: message(e) }); }
}

/** Save `next` (an edit of the current setup). */
export async function saveSetup(next: RoutingConfig): Promise<void> {
  const p = await plant();
  const prev = state.cfg;
  if (!p || !prev) return;
  set({ cfg: next, error: "" });
  const ids = new Map<string, string>();
  try {
    for (const s of stepsFor(prev, next)) {
      if (s.kind === "team-create") ids.set(s.client_id, (await api.post<{ id: string }>(`/plants/${enc(p)}/teams`, { body: s.body })).id);
      else if (s.kind === "team-update") await api.put(`/plants/${enc(p)}/teams/${enc(s.id)}`, { body: s.body });
      else if (s.kind === "team-delete") await api.delete(`/teams/${enc(s.id)}`);
      else if (s.kind === "rules") await api.put(`/plants/${enc(p)}/routing/rules`, { body: { rules: mapTeamIds(s.rules, ids) } });
      else if (s.kind === "owner") await api.put(`/plants/${enc(p)}/routing/owners`, { body: { ...s.body, team_id: ids.get(s.body.team_id) ?? s.body.team_id } });
      else await api.put(`/plants/${enc(p)}/routing/settings`, { body: s.body });
    }
  } catch (e) { set({ error: message(e) }); }
  await loadSetup();
}

/** Loads once it is known whether this person may see the links (brief 386). */
function useSetup(): void {
  const may = useMayRead("/plants/{plant_id}/access-links");
  useEffect(() => {
    if (may === undefined) return;
    askLinks = may;
    void loadSetup();
  }, [may]);
}

export function useServerRoutingConfig(blank: () => RoutingConfig): { cfg: RoutingConfig; ready: boolean; error: string; update: (fn: (c: RoutingConfig) => RoutingConfig) => void } {
  const s = useSyncExternalStore(subscribe, snap, snap);
  useSetup();
  const update = useCallback((fn: (c: RoutingConfig) => RoutingConfig) => { if (state.cfg) void saveSetup(fn(state.cfg)); }, []);
  return { cfg: s.cfg ?? blank(), ready: s.ready, error: s.error, update };
}

/* ---------- board and guest links ---------- */

export function useServerAccessLinks() {
  const s = useSyncExternalStore(subscribe, snap, snap);
  useSetup();
  const make = useCallback(async (body: Record<string, unknown>): Promise<AccessLink> => {
    const p = await plant();
    if (!p) throw new Error("There is no plant yet.");
    const l = await api.post<ApiLink>(`/plants/${enc(p)}/access-links`, { body });
    await loadSetup();
    return linkFromApi(l, String(body.your_name ?? ""));
  }, []);
  const board = s.links.find((l) => l.kind === "board") ?? null;
  return {
    links: s.links, board, error: s.error,
    createBoard: (by: string) => make({ your_name: by || ME.name, kind: "board" }),
    createGuest: (ticketId: string, label: string, days: number, by: string) => make({ your_name: by || ME.name, kind: "guest", ticket_id: ticketId, label, days }),
    revoke: async (token: string) => {
      const l = s.links.find((x) => x.token === token || x.id === token);
      if (!l?.id) return;
      try { await api.delete(`/access-links/${enc(l.id)}`); } catch (e) { set({ error: message(e) }); }
      await loadSetup();
    },
  };
}

/* ---------- acting on a routed ticket: the server decides, the screen shows its answer ---------- */

export function useServerRoutingActions(): {
  take: (t: Ticket) => string | null; accept: (t: Ticket) => string | null; handBack: (t: Ticket, reason: string) => string | null;
  reassign: (t: Ticket, to: Person, reason: string) => string | null; handOff: (t: Ticket, h: HandOff) => string | null; release: (t: Ticket, signoffId: string) => string | null;
} {
  const run = (t: Ticket, path: string, body: Record<string, unknown> = {}): string | null => {
    void api.post(`/tickets/${enc(t.id)}/${path}`, { body: { your_name: ME.name, ...body } })
      .then(() => loadTicket(t.id), (e) => { set({ error: message(e) }); return loadTicket(t.id); });
    return null;
  };
  return {
    take: (t) => run(t, "take"), accept: (t) => run(t, "take"),
    handBack: (t, reason) => run(t, "hand-back", { reason }),
    reassign: (t, to, reason) => run(t, "reassign", { reason, to: { user_id: to.id, name: to.name } }),
    handOff: (t, h) => run(t, "hand-off", { team_id: h.team_id, mode: h.mode, label: h.label ?? "", note: h.note ?? "" }),
    release: (t, signoffId) => {
      void api.post(`/ticket-signoffs/${enc(signoffId)}/release`, { body: { your_name: ME.name } })
        .then(() => loadTicket(t.id), (e) => { set({ error: message(e) }); return loadTicket(t.id); });
      return null;
    },
  };
}

/* ---------- no login: the token is the access ---------- */

export interface PublicBoard { state: "loading" | "ok" | "gone"; groups: ReturnType<typeof groupBoard> }

export function usePublicBoard(token: string): PublicBoard {
  const key = `board:${token}`;
  const s = useSyncExternalStore(subscribePublic, () => pub.get(key) ?? LOADING, () => LOADING);
  useEffect(() => {
    const load = () => api.get<{ items: BoardItem[] }>(`/public/board/${enc(token)}`).then(
      (r) => setPub(key, { state: "ok", groups: groupBoard(r.items) }), () => setPub(key, { state: "gone", groups: [] }));
    void load();
    const t = window.setInterval(() => { if (!document.hidden) void load(); }, 30_000);
    return () => window.clearInterval(t);
  }, [token, key]);
  return s as PublicBoard;
}

export interface PublicGuest {
  state: "loading" | "ok" | "gone";
  ticket: { number: number; title: string; description: string; status: string; priority: string; fault_code: string | null; machine: string | null; comments: { id: string; at: string; by: string; text: string }[]; shared_with: string; expires_at: string | null } | null;
}

export function usePublicGuest(token: string): PublicGuest & { reload: () => void } {
  const key = `guest:${token}`;
  const s = useSyncExternalStore(subscribePublic, () => pub.get(key) ?? LOADING_G, () => LOADING_G);
  const load = useCallback(() => api.get<NonNullable<PublicGuest["ticket"]>>(`/public/guest/${enc(token)}`).then(
    (r) => setPub(key, { state: "ok", ticket: r }), () => setPub(key, { state: "gone", ticket: null })), [token, key]);
  useEffect(() => { void load(); }, [load]);
  return { ...(s as PublicGuest), reload: () => { void load(); } };
}

export async function guestCommentServer(token: string, text: string): Promise<string | null> {
  if (!text.trim()) return "Write something first.";
  try { await api.post(`/public/guest/${enc(token)}/comments`, { body: { text: text.trim() } }); return null; }
  catch (e) { return e instanceof ApiError && e.status === 404 ? "This link is no longer valid." : message(e); }
}

const LOADING: PublicBoard = { state: "loading", groups: [] };
const LOADING_G: PublicGuest = { state: "loading", ticket: null };
const pub = new Map<string, PublicBoard | PublicGuest>();
const pubListeners = new Set<() => void>();
const subscribePublic = (cb: () => void) => { pubListeners.add(cb); return () => { pubListeners.delete(cb); }; };
function setPub(key: string, v: PublicBoard | PublicGuest) { pub.set(key, v); pubListeners.forEach((f) => f()); }
