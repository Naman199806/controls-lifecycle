"use client";
/**
 * Project boards saved on the server (brief 203). Signed in, a project's items, saved views, custom fields and status
 * posts live behind the `project_board` routes, so everyone on the plant sees the same board. Nothing is written to
 * localStorage here. Demo mode keeps the in-browser boards (board-store.ts), labelled sample.
 *
 * A change shows at once and is sent in order, one at a time per project (so a move never overtakes the add it follows).
 * A new item or view has a temporary id until the server answers with the real one; later changes use the real id.
 * If the server refuses, the board goes back to the server's version and says why.
 */
import { useCallback, useEffect, useMemo, useSyncExternalStore } from "react";
import { api, ApiError, API_CONFIGURED } from "@/lib/api";
import { changeLog } from "@/lib/api/optimistic";
import { moveItem as moveItemIn, statusLabel } from "./board-logic";
import type { BoardConfig, Health, Item, Layout, StatusPost, View, ViewConfig } from "./board-types";
import { boardFromApi, emptyServerBoard, itemBody, itemPatchBody, type ApiBoard, type StoredBoard } from "./board-map";
import type { BoardApi } from "./board-store";
import type { TemplateStarter } from "./templates";

export const SERVER_BOARDS = API_CONFIGURED;
const enc = encodeURIComponent;
const uid = () => globalThis.crypto?.randomUUID?.() ?? `${Date.now()}-${Math.random().toString(16).slice(2)}`;

interface State { boards: Record<string, StoredBoard>; titles: Record<string, string>; ticketProjects: Record<string, { project_id: string; title: string; status: string; href: string }[]>; error: string }
let state: State = { boards: {}, titles: {}, ticketProjects: {}, error: "" };
const listeners = new Set<() => void>();
const set = (p: Partial<State>) => { state = { ...state, ...p }; listeners.forEach((f) => f()); };
const subscribe = (cb: () => void) => { listeners.add(cb); return () => { listeners.delete(cb); }; };
const snap = () => state;
const message = (e: unknown) => (e instanceof ApiError ? e.message : e instanceof Error ? e.message : "That did not work.");

const idMap = new Map<string, string>();
const real = (id: string | null | undefined): string | null => (id ? idMap.get(id) ?? id : null);
const queues = new Map<string, Promise<unknown>>();
/** The newest move per project, so a refused older move does not undo a newer one (brief 260). */
const moves = changeLog();
/** One project's changes go to the server one after another. */
function enqueue(projectId: string, fn: () => Promise<void>, undo?: () => string) {
  const next = (queues.get(projectId) ?? Promise.resolve()).then(fn).catch(async (e) => {
    // Brief 260: put the card back where it was at once (when nothing newer touched the board), say why, then reload.
    const back = undo?.();
    set({ error: back ? `${message(e)} ${back}` : message(e) });
    await loadBoard(projectId);
  });
  queues.set(projectId, next);
}

export async function loadBoard(projectId: string, title = ""): Promise<void> {
  try {
    const a = await api.get<ApiBoard>(`/projects/${enc(projectId)}/board`);
    const t = title || state.titles[projectId] || state.boards[projectId]?.title || "";
    set({ boards: { ...state.boards, [projectId]: boardFromApi(a, t) }, titles: { ...state.titles, [projectId]: t } });
  } catch (e) { set({ error: message(e) }); }
}

function change(projectId: string, f: (b: StoredBoard) => StoredBoard, blank: BoardConfig, title = "") {
  const cur = state.boards[projectId] ?? emptyServerBoard(projectId, title, blank);
  set({ boards: { ...state.boards, [projectId]: f(cur) }, error: "" });
}

/** Make a project's board from a template: the config, then the starter items. */
export async function applyTemplateServer(projectId: string, title: string, starter: TemplateStarter, lineIds: string[], goal: string, blank: BoardConfig,
  milestoneIds: Record<string, string> = {}): Promise<StoredBoard> {
  const cfg: BoardConfig = { ...starter.config, line_ids: lineIds };
  await api.put(`/projects/${enc(projectId)}/board`, { body: { board: cfg, goal } });
  for (const i of starter.items) {
    await api.post(`/projects/${enc(projectId)}/items`, { body: { title: i.title, status: i.status, team: i.team, kind: i.kind, priority: i.priority, start_on: i.start_on, due_on: i.due_on, milestone_id: milestoneIds[i.phase ?? ""] ?? null } });
  }
  set({ titles: { ...state.titles, [projectId]: title } });
  await loadBoard(projectId, title);
  return state.boards[projectId] ?? emptyServerBoard(projectId, title, blank);
}

export function useServerBoard(projectId: string, title: string, blank: BoardConfig): BoardApi & { error: string } {
  const s = useSyncExternalStore(subscribe, snap, snap);
  useEffect(() => { void loadBoard(projectId, title); }, [projectId, title]);
  const data = useMemo<StoredBoard>(() => s.boards[projectId] ?? emptyServerBoard(projectId, title, blank), [s.boards, projectId, title, blank]);
  const m = useCallback((f: (b: StoredBoard) => StoredBoard) => change(projectId, f, blank, title), [projectId, blank, title]);
  const post = useCallback(<T = unknown>(path: string, body?: unknown) => api.post<T>(path, { body }), []);

  const swap = useCallback((tempId: string, item: Item) => {
    idMap.set(tempId, item.id);
    m((b) => ({ ...b, items: b.items.map((i) => (i.id === tempId ? { ...item, position: Number(item.position) } : i)) }));
  }, [m]);

  return useMemo(() => ({
    data, error: s.error,
    setConfig: (board, goal) => {
      const keys = new Set(board.statuses.map((x) => x.key));
      const stranded = data.items.filter((i) => !keys.has(i.status)).length;
      if (stranded) return `${stranded} item${stranded === 1 ? " is" : "s are"} in a status you removed: move ${stranded === 1 ? "it" : "them"} first.`;
      m((b) => ({ ...b, board, goal: goal ?? b.goal }));
      enqueue(projectId, async () => { await api.put(`/projects/${enc(projectId)}/board`, { body: { board, goal: goal ?? data.goal } }); });
      return null;
    },
    addItem: (n) => {
      const status = n.status ?? data.board.statuses[0].key;
      const pos = Math.max(0, ...data.items.filter((i) => i.status === status).map((i) => i.position)) + 1;
      const it: Item = { id: uid(), project_id: projectId, ticket_id: null, owner_name: null, assignee_name: null, team: "", kind: "task", priority: "normal",
        line_id: null, machine_id: null, start_on: null, due_on: null, milestone_id: null, estimate_h: null, cost: null, custom: {}, ...n, status, position: pos };
      m((b) => ({ ...b, items: [...b.items, it] }));
      enqueue(projectId, async () => { swap(it.id, await post<Item>(`/projects/${enc(projectId)}/items`, { ...itemBody(n), status })); });
      return it;
    },
    addTickets: (tickets, status) => {
      const have = new Set(data.items.map((i) => i.ticket_id).filter(Boolean));
      const fresh = tickets.filter((t) => !have.has(t.id));
      if (fresh.length) {
        enqueue(projectId, async () => { await post(`/projects/${enc(projectId)}/items/tickets`, { ticket_ids: fresh.map((t) => t.id), status: status ?? data.board.statuses[0].key }); await loadBoard(projectId); });
      }
      return fresh.length;
    },
    updateItem: (id, patch) => {
      m((b) => ({ ...b, items: b.items.map((i) => (i.id === id ? { ...i, ...patch, id: i.id, project_id: i.project_id } : i)) }));
      enqueue(projectId, async () => {
        const rid = real(id);
        if (!rid) return;
        const body = itemPatchBody(patch);
        if (Object.keys(body).length) await api.put(`/project-items/${enc(rid)}`, { body });
        if (patch.status) await post(`/project-items/${enc(rid)}/move`, { status: patch.status });
      });
    },
    move: (id, status, beforeId = null) => {
      const was = state.boards[projectId]?.items;
      const mine = moves.begin(projectId);
      m((b) => ({ ...b, items: moveItemIn(b.items, id, status, beforeId) }));
      enqueue(projectId, async () => { const rid = real(id); if (rid) await post(`/project-items/${enc(rid)}/move`, { status, before_id: real(beforeId) }); moves.done(mine); }, () => {
        if (!was || !moves.isLatest(mine)) return "";
        moves.done(mine);
        change(projectId, (b) => ({ ...b, items: was }), blank, title);
        return "The card is back where it was.";
      });
    },
    remove: (id) => {
      m((b) => ({ ...b, items: b.items.filter((i) => i.id !== id) }));
      enqueue(projectId, async () => { const rid = real(id); if (rid) await api.delete(`/project-items/${enc(rid)}`); });
    },
    convert: (id, ticketId) => {
      const cur = data.items.find((i) => i.id === id);
      m((b) => ({ ...b, items: b.items.map((i) => (i.id === id ? { ...i, ticket_id: ticketId } : i)) }));
      // The server has no "attach a ticket to a draft": add the ticket in the draft's place, in the same status.
      enqueue(projectId, async () => {
        const rid = real(id);
        if (rid) await api.delete(`/project-items/${enc(rid)}`);
        await post(`/projects/${enc(projectId)}/items`, { ticket_id: ticketId, status: cur?.status });
        await loadBoard(projectId);
      });
    },
    saveView: (name, layout: Layout, config: ViewConfig) => {
      const v: View = { id: uid(), name: name.trim() || "Untitled view", layout, config, position: data.views.length };
      m((b) => ({ ...b, views: [...b.views, v] }));
      enqueue(projectId, async () => {
        const made = await post<View>(`/projects/${enc(projectId)}/views`, { name: v.name, layout, config });
        idMap.set(v.id, made.id);
        m((b) => ({ ...b, views: b.views.map((x) => (x.id === v.id ? made : x)) }));
      });
      return v;
    },
    updateView: (id, patch) => {
      m((b) => ({ ...b, views: b.views.map((v) => (v.id === id ? { ...v, ...patch } : v)) }));
      enqueue(projectId, async () => { const rid = real(id); if (rid) await api.put(`/project-views/${enc(rid)}`, { body: patch }); });
    },
    removeView: (id) => {
      m((b) => ({ ...b, views: b.views.filter((v) => v.id !== id) }));
      enqueue(projectId, async () => { const rid = real(id); if (rid) await api.delete(`/project-views/${enc(rid)}`); });
    },
    post: (health: Health, note: string, by: string) => {
      const p: StatusPost = { id: uid(), health, note: note.trim(), author_name: by, created_at: new Date().toISOString() };
      m((b) => ({ ...b, posts: [p, ...b.posts] }));
      enqueue(projectId, async () => { await post(`/projects/${enc(projectId)}/status-posts`, { health, note: p.note, author_name: by || "Unknown" }); await loadBoard(projectId); });
    },
  }), [data, s.error, m, projectId, swap, post, blank, title]);
}

/** Boards of the projects on screen (the list shows progress and risk for each). */
export function useServerBoards(ids: string[]): Record<string, StoredBoard> {
  const s = useSyncExternalStore(subscribe, snap, snap);
  const key = ids.join(",");
  useEffect(() => { for (const id of key.split(",").filter(Boolean)) if (!state.boards[id]) void loadBoard(id); }, [key]);
  return s.boards;
}

async function loadTicketProjects(ticketId: string): Promise<void> {
  const r = await api.get<{ project_id: string; title: string; status_label: string }[]>(`/tickets/${enc(ticketId)}/projects`);
  set({ ticketProjects: { ...state.ticketProjects, [ticketId]: r.map((p) => ({ project_id: p.project_id, title: p.title, status: p.status_label, href: `/projects/${enc(p.project_id)}` })) } });
}

export async function addTicketServer(projectId: string, ticketId: string): Promise<void> {
  await api.post(`/projects/${enc(projectId)}/items/tickets`, { body: { ticket_ids: [ticketId] } });
  await Promise.all([loadBoard(projectId), loadTicketProjects(ticketId)]);
}

/** The project(s) a ticket is in and its status in each. */
export function useServerTicketProjects(ticketId: string): { project_id: string; title: string; status: string; href: string }[] {
  const s = useSyncExternalStore(subscribe, snap, snap);
  useEffect(() => { loadTicketProjects(ticketId).catch(() => {}); }, [ticketId]);
  return s.ticketProjects[ticketId] ?? [];
}

export { statusLabel };
