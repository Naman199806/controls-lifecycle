/** Offline demo for papercuts (no API configured): kept in sessionStorage so a flag survives navigation. */
import type { Papercut, PapercutIn, PapercutList, PapercutPatch } from "./types";

const KEY = "cl.mock-papercuts.v1";
let mem: Papercut[] | null = null;

const seed = (): Papercut[] => [{
  id: "pc-seed-1", text: "Closing a ticket with a fix takes too many clicks", page: "/tickets", role: "Controls", has_screenshot: false,
  status: "planned", reply: "Planned for the next release: one Close with fix button.", replied_at: "2026-12-16T10:00:00Z", reply_seen: false,
  created_at: "2026-12-15T08:30:00Z", mine: true,
}];

function load(): Papercut[] {
  if (mem) return mem;
  try { const raw = window.sessionStorage.getItem(KEY); mem = raw ? (JSON.parse(raw) as Papercut[]) : seed(); } catch { mem = seed(); }
  return mem;
}
function save(list: Papercut[]) {
  mem = list;
  try { window.sessionStorage.setItem(KEY, JSON.stringify(list)); } catch { /* storage blocked: lives until reload */ }
}
const newestFirst = (l: Papercut[]) => [...l].sort((a, b) => b.created_at.localeCompare(a.created_at) || (a.id < b.id ? 1 : -1));

export const mockFlag = (p: PapercutIn): Papercut => {
  const row: Papercut = {
    id: `pc-${Date.now().toString(36)}${Math.random().toString(16).slice(2, 6)}`, text: p.text, page: p.page, role: p.role,
    has_screenshot: !!p.screenshot, status: "new", reply: null, replied_at: null, reply_seen: false,
    created_at: new Date().toISOString(), mine: true,
  };
  save([row, ...load()]);
  return row;
};
export const mockMine = (): PapercutList => {
  const items = newestFirst(load().filter((p) => p.mine));
  return { items, unread_replies: items.filter((p) => p.reply && !p.reply_seen).length };
};
export const mockSeen = () => save(load().map((p) => (p.reply ? { ...p, reply_seen: true } : p)));
export const mockAll = (status?: string): PapercutList => ({ items: newestFirst(load()).filter((p) => !status || p.status === status), next_cursor: null });
export const mockAnswer = (id: string, patch: PapercutPatch): Papercut => {
  const list = load();
  const row = list.find((p) => p.id === id);
  if (!row) throw new Error("That papercut is gone.");
  const next: Papercut = { ...row, status: patch.status ?? row.status };
  if (patch.reply) { next.reply = patch.reply; next.replied_at = new Date().toISOString(); next.reply_seen = false; }
  save(list.map((p) => (p.id === id ? next : p)));
  return next;
};
