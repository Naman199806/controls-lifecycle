/** Project boards on the server (brief 203): the pure part. Server rows <-> the shapes the screens use. No network, no React, no storage. */
import type { BoardConfig, BoardData, Item, StatusPost } from "./board-types";

export type StoredBoard = BoardData & { title: string };
export type NewItem = Partial<Omit<Item, "id" | "project_id" | "position">> & { title: string };

export interface ApiBoard extends Omit<BoardData, "posts"> { posts: StatusPost[] }
export const emptyServerBoard = (projectId: string, title = "", blank: BoardConfig): StoredBoard => ({ project_id: projectId, goal: "", board: blank, items: [], views: [], posts: [], title });

/** The server's board as the screens' board. Item fields line up one for one; positions are numbers. */
export function boardFromApi(a: ApiBoard, title: string): StoredBoard {
  return { ...a, items: a.items.map((i) => ({ ...i, position: Number(i.position) })), title };
}

/** The JSON for adding an item: only what the server takes, nothing the screen computes. */
export function itemBody(n: NewItem): Record<string, unknown> {
  return omit(n as Record<string, unknown>, ["id", "project_id", "position"]);
}

const omit = (o: Record<string, unknown>, keys: string[]): Record<string, unknown> => Object.fromEntries(Object.entries(o).filter(([k]) => !keys.includes(k)));

/** The JSON for changing an item. Status changes go through /move, not here. */
export function itemPatchBody(patch: Partial<Item>): Record<string, unknown> {
  return omit(patch as Record<string, unknown>, ["id", "project_id", "position", "status", "ticket_id"]);
}

