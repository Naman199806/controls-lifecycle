"use client";
/**
 * Where project boards live in the browser demo (brief 201). The tables and routes exist (db/migrations/0201,
 * services/api routes/project_board.py) but are wired by the lead, like tickets (brief 195): until then each project's
 * items, saved views, fields and status posts are kept in this browser (localStorage) behind one external-store hook, so
 * the board, table, timeline, project home, the projects list and a ticket's side panel all agree. Offline demo mode
 * starts with a synthetic board on the sample projects. Read-only toward the plant: nothing here writes to a PLC, MES or CMMS.
 */
import { useCallback, useMemo, useSyncExternalStore } from "react";
import { API_CONFIGURED } from "@/lib/api";
import { defaultBoard, moveItem as moveItemIn, statusLabel } from "./board-logic";
import { DEFAULT_VIEW, type BoardConfig, type BoardData, type Health, type Item, type Layout, type StatusPost, type View, type ViewConfig } from "./board-types";
import { seedBoards } from "./board-seed";
import type { TemplateStarter } from "./templates";
import { addTicketServer, applyTemplateServer, SERVER_BOARDS, useServerBoard, useServerBoards, useServerTicketProjects } from "./board-server";

const KEY = "racklore.projects.board.v1";
const listeners = new Set<() => void>();
const memory = new Map<string, string>();
/** The project's title is kept beside its board so a ticket's side panel can name the project without a fetch. */
export type StoredBoard = BoardData & { title: string };
type All = Record<string, StoredBoard>;

function read(): string { if (SERVER_BOARDS) return ""; try { return window.localStorage.getItem(KEY) ?? ""; } catch { return ""; } }
function write(v: string) {
  try { window.localStorage.setItem(KEY, v); memory.delete(KEY); } catch { memory.set(KEY, v); }
  listeners.forEach((f) => f());
}
const get = () => memory.get(KEY) ?? read();
function subscribe(cb: () => void) {
  listeners.add(cb);
  window.addEventListener("storage", cb);
  return () => { listeners.delete(cb); window.removeEventListener("storage", cb); };
}

let seeded: string | null = null;
function raw(): string {
  const have = get();
  if (have) return have;
  if (seeded === null) seeded = JSON.stringify(API_CONFIGURED ? {} : seedBoards());
  return seeded;
}
const parse = (s: string): All => { try { const v = JSON.parse(s); return v && typeof v === "object" && !Array.isArray(v) ? v : {}; } catch { return {}; } };
const uid = () => (globalThis.crypto?.randomUUID?.() ?? `${Date.now()}-${Math.random().toString(16).slice(2)}`);
const all = (): All => parse(raw());
const save = (a: All) => write(JSON.stringify(a));

export const emptyBoard = (projectId: string, title = ""): StoredBoard => ({ project_id: projectId, goal: "", board: defaultBoard(), items: [], views: [], posts: [], title });

/** Change one project's board and save it. */
function mutate(projectId: string, f: (b: StoredBoard) => StoredBoard, title?: string) {
  const a = all();
  const cur = a[projectId] ?? emptyBoard(projectId, title);
  a[projectId] = f(title && !cur.title ? { ...cur, title } : cur);
  save(a);
}

/** Make a project's board from a template (statuses, fields, windows, starter items). */
export function applyTemplate(projectId: string, title: string, starter: TemplateStarter, lineIds: string[], goal = "",
  milestoneIds: Record<string, string> = {}): StoredBoard | Promise<StoredBoard> {
  if (SERVER_BOARDS) return applyTemplateServer(projectId, title, starter, lineIds, goal, defaultBoard(), milestoneIds);
  const cfg: BoardConfig = { ...starter.config, line_ids: lineIds };
  const items: Item[] = starter.items.map((i, n) => ({
    id: uid(), project_id: projectId, ticket_id: null, title: i.title, status: i.status, owner_name: null, assignee_name: null, team: i.team,
    kind: i.kind, priority: i.priority, line_id: null, machine_id: null, start_on: i.start_on, due_on: i.due_on, milestone_id: milestoneIds[i.phase ?? ""] ?? null,
    estimate_h: null, cost: null, custom: {}, position: n + 1,
  }));
  const b: StoredBoard = { project_id: projectId, goal, board: cfg, items, views: [], posts: [], title };
  const a = all();
  a[projectId] = b;
  save(a);
  return b;
}

export interface NewItem extends Partial<Omit<Item, "id" | "project_id" | "position">> { title: string }

export interface BoardApi {
  data: StoredBoard;
  setConfig: (board: BoardConfig, goal?: string) => string | null;
  addItem: (n: NewItem) => Item;
  addTickets: (tickets: { id: string; title: string; owner: string | null; team: string; kind: string; priority: Item["priority"]; line_id: string | null; machine_id: string | null; due_on: string | null }[], status?: string) => number;
  updateItem: (id: string, patch: Partial<Item>) => void;
  move: (id: string, status: string, beforeId?: string | null) => void;
  remove: (id: string) => void;
  convert: (id: string, ticketId: string) => void;
  saveView: (name: string, layout: Layout, config: ViewConfig) => View;
  updateView: (id: string, patch: { name?: string; config?: ViewConfig }) => void;
  removeView: (id: string) => void;
  post: (health: Health, note: string, by: string) => void;
}

/** Add one ticket to a project from outside its board (the ticket side panel, brief 222). Already there: nothing happens. */
export async function addTicketToProject(projectId: string, title: string, t: { id: string; title: string; owner: string | null; team: string; kind: string; priority: Item["priority"]; line_id: string | null; machine_id: string | null; due_on: string | null }): Promise<void> {
  if (SERVER_BOARDS) return addTicketServer(projectId, t.id);
  mutate(projectId, (b) => {
    if (b.items.some((i) => i.ticket_id === t.id)) return b;
    const status = b.board.statuses[0].key;
    const position = Math.max(0, ...b.items.filter((i) => i.status === status).map((i) => i.position)) + 1;
    return { ...b, items: [...b.items, {
      id: uid(), project_id: projectId, ticket_id: t.id, title: t.title, status, owner_name: t.owner, assignee_name: null, team: t.team, kind: t.kind,
      priority: t.priority, line_id: t.line_id, machine_id: t.machine_id, start_on: null, due_on: t.due_on, milestone_id: null, estimate_h: null, cost: null, custom: {}, position,
    }] };
  }, title);
}

export function useBoard(projectId: string, title = ""): BoardApi & { error?: string } {
  // SERVER_BOARDS is fixed for the page load, so the same hooks run every render.
  // eslint-disable-next-line react-hooks/rules-of-hooks
  if (SERVER_BOARDS) return useServerBoard(projectId, title, DEFAULT_BOARD);
  // eslint-disable-next-line react-hooks/rules-of-hooks
  return useLocalBoard(projectId, title);
}

const DEFAULT_BOARD = defaultBoard();

function useLocalBoard(projectId: string, title = ""): BoardApi {
  const r = useSyncExternalStore(subscribe, raw, () => "{}");
  const data = useMemo<StoredBoard>(() => parse(r)[projectId] ?? emptyBoard(projectId, title), [r, projectId, title]);
  const m = useCallback((f: (b: StoredBoard) => StoredBoard) => mutate(projectId, f, title), [projectId, title]);

  return useMemo<BoardApi>(() => ({
    data,
    setConfig: (board, goal) => {
      const keys = new Set(board.statuses.map((s) => s.key));
      const stranded = data.items.filter((i) => !keys.has(i.status)).length;
      if (stranded) return `${stranded} item${stranded === 1 ? " is" : "s are"} in a status you removed: move ${stranded === 1 ? "it" : "them"} first.`;
      m((b) => ({ ...b, board, goal: goal ?? b.goal }));
      return null;
    },
    addItem: (n) => {
      const status = n.status ?? data.board.statuses[0].key;
      const pos = Math.max(0, ...data.items.filter((i) => i.status === status).map((i) => i.position)) + 1;
      const it: Item = { id: uid(), project_id: projectId, ticket_id: null, owner_name: null, assignee_name: null, team: "", kind: "task", priority: "normal",
        line_id: null, machine_id: null, start_on: null, due_on: null, milestone_id: null, estimate_h: null, cost: null, custom: {}, ...n, status, position: pos };
      m((b) => ({ ...b, items: [...b.items, it] }));
      return it;
    },
    addTickets: (tickets, status) => {
      const have = new Set(data.items.map((i) => i.ticket_id).filter(Boolean));
      const st = status ?? data.board.statuses[0].key;
      let pos = Math.max(0, ...data.items.filter((i) => i.status === st).map((i) => i.position));
      const fresh = tickets.filter((t) => !have.has(t.id)).map((t): Item => ({
        id: uid(), project_id: projectId, ticket_id: t.id, title: t.title, status: st, owner_name: t.owner, assignee_name: null, team: t.team, kind: t.kind,
        priority: t.priority, line_id: t.line_id, machine_id: t.machine_id, start_on: null, due_on: null, milestone_id: null, estimate_h: null, cost: null,
        custom: {}, position: ++pos,
      }));
      if (fresh.length) m((b) => ({ ...b, items: [...b.items, ...fresh] }));
      return fresh.length;
    },
    updateItem: (id, patch) => m((b) => ({ ...b, items: b.items.map((i) => (i.id === id ? { ...i, ...patch, id: i.id, project_id: i.project_id } : i)) })),
    move: (id, status, beforeId = null) => m((b) => ({ ...b, items: moveItemIn(b.items, id, status, beforeId) })),
    remove: (id) => m((b) => ({ ...b, items: b.items.filter((i) => i.id !== id) })),
    convert: (id, ticketId) => m((b) => ({ ...b, items: b.items.map((i) => (i.id === id ? { ...i, ticket_id: ticketId } : i)) })),
    saveView: (name, layout, config) => {
      const v: View = { id: uid(), name: name.trim() || "Untitled view", layout, config, position: data.views.length };
      m((b) => ({ ...b, views: [...b.views, v] }));
      return v;
    },
    updateView: (id, patch) => m((b) => ({ ...b, views: b.views.map((v) => (v.id === id ? { ...v, ...patch } : v)) })),
    removeView: (id) => m((b) => ({ ...b, views: b.views.filter((v) => v.id !== id) })),
    post: (health, note, by) => m((b) => ({ ...b, posts: [{ id: uid(), health, note: note.trim(), author_name: by, created_at: new Date().toISOString() } satisfies StatusPost, ...b.posts] })),
  }), [data, m, projectId]);
}

/** Every board, for the projects list (progress, at-risk flag). */
export function useAllBoards(ids: string[] = []): Record<string, StoredBoard> {
  // eslint-disable-next-line react-hooks/rules-of-hooks
  if (SERVER_BOARDS) return useServerBoards(ids);
  // eslint-disable-next-line react-hooks/rules-of-hooks
  return useLocalBoards();
}

function useLocalBoards(): Record<string, StoredBoard> {
  const r = useSyncExternalStore(subscribe, raw, () => "{}");
  return useMemo(() => parse(r), [r]);
}

/** The project(s) a ticket sits in, and its status inside each (the ticket side panel). */
export function useTicketProjects(ticketId: string, lineHref = (b: StoredBoard) => `/projects/${encodeURIComponent(b.project_id)}`): { project_id: string; title: string; status: string; href: string }[] {
  // eslint-disable-next-line react-hooks/rules-of-hooks
  if (SERVER_BOARDS) return useServerTicketProjects(ticketId);
  // eslint-disable-next-line react-hooks/rules-of-hooks
  return useLocalTicketProjects(ticketId, lineHref);
}

function useLocalTicketProjects(ticketId: string, lineHref: (b: StoredBoard) => string): { project_id: string; title: string; status: string; href: string }[] {
  const boards = useAllBoards();
  return useMemo(() => Object.values(boards).flatMap((b) => {
    const it = b.items.find((i) => i.ticket_id === ticketId);
    return it ? [{ project_id: b.project_id, title: b.title || "Project", status: statusLabel(b.board, it.status), href: lineHref(b) }] : [];
  }), [boards, ticketId, lineHref]);
}

export { DEFAULT_VIEW };
