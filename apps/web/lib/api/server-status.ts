/** What the web app knows about the API server, shared by every request (brief 151).
 *
 *  `unknown`: nothing answered yet (or mock mode). `up`: the last request got an answer.
 *  `waking`: a request timed out and /health did not answer, so a free host is booting (about a minute).
 *  `down`: it stayed silent past the wake budget. `lastSyncAt` is the time of the last successful answer:
 *  data on screen is at least that fresh, and no fresher while the server is waking or down. */

export type ServerState = "unknown" | "up" | "waking" | "down";

export interface ServerStatus {
  state: ServerState;
  /** ms since epoch of the last successful API answer, or null. */
  lastSyncAt: number | null;
  /** ms since epoch when the current wake started, or null. */
  wakingSince: number | null;
}

const INITIAL: ServerStatus = { state: "unknown", lastSyncAt: null, wakingSince: null };

let current: ServerStatus = INITIAL;
const listeners = new Set<() => void>();

function set(next: ServerStatus) {
  if (next.state === current.state && next.lastSyncAt === current.lastSyncAt && next.wakingSince === current.wakingSince) return;
  current = next;
  for (const fn of listeners) fn();
}

export function getServerStatus(): ServerStatus {
  return current;
}

/** Snapshot for server rendering (React's useSyncExternalStore): always the initial state. */
export function getInitialServerStatus(): ServerStatus {
  return INITIAL;
}

export function subscribeServerStatus(fn: () => void): () => void {
  listeners.add(fn);
  return () => {
    listeners.delete(fn);
  };
}

export function markServerUp(now: number = Date.now()) {
  set({ state: "up", lastSyncAt: now, wakingSince: null });
}

export function markServerWaking(now: number = Date.now()) {
  if (current.state === "waking") return;
  set({ ...current, state: "waking", wakingSince: now });
}

export function markServerDown() {
  set({ ...current, state: "down", wakingSince: null });
}

/** Tests only. */
export function resetServerStatus() {
  current = INITIAL;
  for (const fn of listeners) fn();
}
