"use client";
/** The floor outbox (brief 205) for changeover taps: saved on the phone (localStorage) and sent in order when the
 *  connection is back, retry-safe by client_id. Same pattern as the stop-reason outbox (brief 211). */
import { useEffect, useSyncExternalStore } from "react";
import { ApiError } from "@/lib/api";
import { translator } from "@/lib/i18n";
import { currentLocale } from "@/lib/i18n/use-locale";
import { isRetryable } from "../floor/queue";
import { changeovers } from "./api";
import { applyResults, parseQueue, waiting, type Queued } from "./logic";

const KEY = "racklore.changeover.outbox.v1";
let state: Queued[] = [];
let loaded = false;
let busy = false;
let sent = 0;
const listeners = new Set<() => void>();

function commit(next: Queued[]) {
  state = next;
  try { window.localStorage.setItem(KEY, JSON.stringify(next)); } catch { /* full: stays in memory */ }
  listeners.forEach((l) => l());
}
function ensureLoaded() {
  if (loaded || typeof window === "undefined") return;
  loaded = true;
  try { state = parseQueue(window.localStorage.getItem(KEY)); } catch { state = []; }
}
const subscribe = (l: () => void) => { listeners.add(l); return () => { listeners.delete(l); }; };
const snapshot = () => { ensureLoaded(); return state; };
const none: Queued[] = [];

export async function flush(): Promise<void> {
  ensureLoaded();
  if (busy || typeof navigator === "undefined" || navigator.onLine === false) return;
  const ready = waiting(state).slice(0, 100);            // already in the order they were tapped
  if (!ready.length) return;
  busy = true;
  try {
    const results = await changeovers.sync(ready.map((x) => ({ ...x, error: undefined })));
    commit(applyResults(state, results));
    sent++;
    listeners.forEach((l) => l());
  } catch (e) {
    if (!isRetryable(e)) {
      const ids = new Set(ready.map((x) => x.client_id));
      const msg = e instanceof ApiError ? e.message : translator(currentLocale())("changeover.refused");
      commit(state.map((x) => (ids.has(x.client_id) ? { ...x, error: msg } : x)));
    }
  } finally {
    busy = false;
  }
  if (waiting(state).length && ready.length === 100) void flush();
}

export function queueOp(op: Queued) {
  ensureLoaded();
  commit([...state, op]);
  void flush();
}
export function discardOp(clientId: string) {
  ensureLoaded();
  commit(state.filter((x) => x.client_id !== clientId));
}

export function useChangeoverOutbox() {
  const queue = useSyncExternalStore(subscribe, snapshot, () => none);
  const sentCount = useSyncExternalStore(subscribe, () => sent, () => 0);
  useEffect(() => {
    const go = () => void flush();
    go();
    window.addEventListener("online", go);
    const timer = window.setInterval(go, 15000);
    return () => { window.removeEventListener("online", go); window.clearInterval(timer); };
  }, []);
  return { queue, waiting: waiting(queue), sentCount };
}
