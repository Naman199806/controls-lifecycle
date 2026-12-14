"use client";
/**
 * Board and guest links in the browser demo (brief 200). The shift board uses one per-plant token an admin can revoke;
 * a guest link opens one ticket for an outside OEM tech or contractor and expires. The API stores the same records as
 * hashes (db/migrations/0200); here they live in localStorage, so a link only works in the browser that made it until the
 * routes are wired. Guests can read and comment, nothing else.
 */
import { useCallback, useMemo, useSyncExternalStore } from "react";
import { applyChange } from "../tickets/logic";
import { mutateTicket } from "../tickets/store";
import type { Person } from "../tickets/types";
import { guestExpiry, linkState, newToken, type AccessLink } from "./logic";
import { SERVER_MODE } from "../tickets/server-store";
import { useServerAccessLinks } from "./server-teams";

const KEY = "racklore.access.v1";
const listeners = new Set<() => void>();
let memory: string | null = null;

function raw(): string {
  if (memory !== null) return memory;
  try { return window.localStorage.getItem(KEY) ?? "[]"; } catch { return "[]"; }
}
function parse(text: string): AccessLink[] { try { const v = JSON.parse(text); return Array.isArray(v) ? v : []; } catch { return []; } }
function save(list: AccessLink[]) {
  const text = JSON.stringify(list);
  try { window.localStorage.setItem(KEY, text); memory = null; } catch { memory = text; }
  listeners.forEach((f) => f());
}
const subscribe = (cb: () => void) => { listeners.add(cb); window.addEventListener("storage", cb); return () => { listeners.delete(cb); window.removeEventListener("storage", cb); }; };
const random = (n: number) => crypto.getRandomValues(new Uint8Array(n));

export interface AccessApi {
  links: AccessLink[];
  /** The plant's one live board link, if any. */
  board: AccessLink | null;
  /** Signed in these answer later (the server makes the token); in the demo at once. */
  createBoard: (by: string) => AccessLink | Promise<AccessLink>;
  createGuest: (ticketId: string, label: string, days: number, by: string) => AccessLink | Promise<AccessLink>;
  revoke: (token: string) => void | Promise<void>;
  error?: string;
}

export function useAccessLinks(): AccessApi {
  // eslint-disable-next-line react-hooks/rules-of-hooks
  if (SERVER_MODE) return useServerAccessLinks();
  // eslint-disable-next-line react-hooks/rules-of-hooks
  return useLocalAccessLinks();
}

function useLocalAccessLinks(): AccessApi {
  const text = useSyncExternalStore(subscribe, raw, () => "[]");
  const links = useMemo(() => parse(text), [text]);
  const board = useMemo(() => links.find((l) => l.kind === "board" && !l.revoked_at) ?? null, [links]);
  const createBoard = useCallback((by: string): AccessLink => {
    const now = new Date();
    // One board link at a time: a new one replaces (revokes) the old, so a lost link is fixed by making another.
    const l: AccessLink = { token: newToken(random), kind: "board", ticket_id: null, label: "Shift board", created_at: now.toISOString(), created_by: by, expires_at: null, revoked_at: null };
    save([l, ...parse(raw()).map((x) => (x.kind === "board" && !x.revoked_at ? { ...x, revoked_at: now.toISOString() } : x))]);
    return l;
  }, []);
  const createGuest = useCallback((ticketId: string, label: string, days: number, by: string): AccessLink => {
    const now = new Date();
    const l: AccessLink = { token: newToken(random), kind: "guest", ticket_id: ticketId, label: label.trim().slice(0, 60) || "Guest", created_at: now.toISOString(), created_by: by, expires_at: guestExpiry(now, days), revoked_at: null };
    save([l, ...parse(raw())]);
    return l;
  }, []);
  const revoke = useCallback((token: string) => save(parse(raw()).map((l) => (l.token === token && !l.revoked_at ? { ...l, revoked_at: new Date().toISOString() } : l))), []);
  return { links, board, createBoard, createGuest, revoke };
}

/** Look a token up (no login: the token is the access). */
export function useLink(token: string): { link: AccessLink | null; state: ReturnType<typeof linkState>; ready: boolean } {
  const text = useSyncExternalStore(subscribe, raw, () => "");
  return useMemo(() => {
    if (!text) return { link: null, state: "unknown" as const, ready: false };
    const link = parse(text).find((l) => l.token === token) ?? null;
    return { link, state: linkState(link, new Date()), ready: true };
  }, [text, token]);
}

/** A guest's comment: recorded on the ticket as "Guest (label)", only while the link is live. */
export function guestComment(token: string, text: string): string | null {
  const link = parse(raw()).find((l) => l.token === token);
  if (linkState(link, new Date()) !== "ok" || !link?.ticket_id) return "This link is no longer valid.";
  if (!text.trim()) return "Write something first.";
  const who: Person = { id: `guest-${token.slice(0, 8)}`, name: `Guest (${link.label})` };
  const at = new Date().toISOString();
  try {
    const ok = mutateTicket(link.ticket_id, (t) => applyChange(t, { kind: "comment", text: text.trim() }, who, at, crypto.randomUUID()));
    return ok ? null : "That ticket is not here.";
  } catch (e) { return e instanceof Error ? e.message : "Could not add the comment."; }
}
