"use client";
/**
 * The stop-reason part of the floor outbox (brief 211): reasons given with no signal wait on the phone (localStorage, the
 * photo as a Blob in the floor app's IndexedDB) and are sent when the connection is back, oldest first, retry-safe by
 * client_id. The 205 ticket outbox is separate; both show up as "waiting to send" on the floor home.
 */
import { useEffect, useSyncExternalStore } from "react";
import { ApiError } from "@/lib/api";
import { translator } from "@/lib/i18n";
import { currentLocale } from "@/lib/i18n/use-locale";
import { transport } from "../floor/api";
import { idbStore } from "../floor/idb";
import { isRetryable } from "../floor/queue";
import { syncReasons } from "./api";
import { REASON_QUEUE_KEY, applyResults, discard as dropOne, enqueue, parseQueue, waiting } from "./logic";
import type { QueuedReason } from "./types";

const BATCH = 100;
let state: QueuedReason[] = [];
let loaded = false;
let busy = false;
let lastSent = 0;
const listeners = new Set<() => void>();

function commit(next: QueuedReason[]) {
  state = next;
  try { window.localStorage.setItem(REASON_QUEUE_KEY, JSON.stringify(next)); } catch { /* full: stays in memory */ }
  listeners.forEach((l) => l());
}
function ensureLoaded() {
  if (loaded || typeof window === "undefined") return;
  loaded = true;
  try { state = parseQueue(window.localStorage.getItem(REASON_QUEUE_KEY)); } catch { state = []; }
}
const subscribe = (l: () => void) => { listeners.add(l); return () => { listeners.delete(l); }; };
const snapshot = () => { ensureLoaded(); return state; };
const serverSnapshot = (): QueuedReason[] => [];

export async function addReason(x: QueuedReason, photo?: Blob | null): Promise<void> {
  ensureLoaded();
  if (photo && x.photo_id) await idbStore.putPhoto(x.photo_id, photo).catch(() => undefined);
  commit(enqueue(state, x));
  void flushReasons();
}

export function discardReason(clientId: string) {
  ensureLoaded();
  const gone = state.find((x) => x.client_id === clientId);
  if (gone?.photo_id) void idbStore.deletePhoto(gone.photo_id).catch(() => undefined);
  commit(dropOne(state, clientId));
}

/** Send what waits. Returns true when the server answered (so the stop list should be loaded again). */
export async function flushReasons(): Promise<boolean> {
  ensureLoaded();
  if (busy || typeof navigator === "undefined" || navigator.onLine === false) return false;
  const ready = waiting(state).sort((a, b) => a.at.localeCompare(b.at)).slice(0, BATCH);
  if (!ready.length) return false;
  busy = true;
  const ids = new Set(ready.map((x) => x.client_id));
  try {
    // photos first: a reason goes only once its photo is on the server
    const items: QueuedReason[] = [];
    for (const x of ready) {
      if (x.photo_id && !x.photo_ref) {
        const blob = await idbStore.getPhoto(x.photo_id).catch(() => null);
        if (!blob) { items.push({ ...x, photo_id: null }); continue; }                 // photo lost: send the reason without it
        const p = await transport.uploadPhoto(x.photo_id, blob);
        items.push({ ...x, photo_ref: p.photo_ref });
      } else items.push(x);
    }
    commit(state.map((x) => items.find((y) => y.client_id === x.client_id) ?? x));
    const results = await syncReasons(items.map((x) => ({
      client_id: x.client_id, stop_id: x.stop_id, segment: x.segment, reason_id: x.reason_id,
      note: x.note, photo_ref: x.photo_ref, confirmed_suggestion: x.confirmed_suggestion,
    })));
    const answered = new Set(results.map((r) => r.client_id));
    for (const x of items) if (answered.has(x.client_id) && x.photo_id) void idbStore.deletePhoto(x.photo_id).catch(() => undefined);
    commit(applyResults(state, results, translator(currentLocale())));
    lastSent = Date.now();
    return true;
  } catch (e) {
    if (!isRetryable(e)) {
      const msg = e instanceof ApiError ? e.message : translator(currentLocale())("stops.refused_batch");
      commit(state.map((x) => (ids.has(x.client_id) ? { ...x, status: "rejected" as const, error: msg } : x)));
    }
    return false;
  } finally { busy = false; }
}

export function useReasonOutbox() {
  const queue = useSyncExternalStore(subscribe, snapshot, serverSnapshot);
  const sent = useSyncExternalStore(subscribe, () => lastSent, () => 0);
  useEffect(() => {
    const go = () => void flushReasons();
    go();
    window.addEventListener("online", go);
    const timer = window.setInterval(go, 15000);
    return () => { window.removeEventListener("online", go); window.clearInterval(timer); };
  }, []);
  return { queue, waiting: waiting(queue), lastSent: sent, add: addReason, discard: discardReason, flush: flushReasons };
}
