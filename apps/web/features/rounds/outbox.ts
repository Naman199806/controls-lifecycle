"use client";
/**
 * The rounds part of the floor outbox (brief 218): a finished round waits on the phone (localStorage, photos as Blobs in
 * the floor app's IndexedDB) and is sent when there is a connection, retry-safe by client_id.
 */
import { useEffect, useRef, useSyncExternalStore } from "react";
import { ApiError } from "@/lib/api";
import { transport } from "../floor/api";
import { idbStore } from "../floor/idb";
import { isRetryable } from "../floor/queue";
import { syncRuns } from "./api";
import { QUEUE_KEY, applyResults, enqueue, parseQueue } from "./logic";
import type { MakeTicket } from "./mock";
import type { QueuedRun, RunResult } from "./types";

interface State { queue: QueuedRun[]; results: Record<string, RunResult>; sent: number }
const EMPTY: State = { queue: [], results: {}, sent: 0 };
let state: State = EMPTY;
let loaded = false;
let busy = false;
const listeners = new Set<() => void>();

function commit(next: Partial<State>) {
  state = { ...state, ...next };
  if (next.queue) try { window.localStorage.setItem(QUEUE_KEY, JSON.stringify(next.queue)); } catch { /* full: stays in memory */ }
  listeners.forEach((l) => l());
}
function ensureLoaded() {
  if (loaded || typeof window === "undefined") return;
  loaded = true;
  try { state = { ...state, queue: parseQueue(window.localStorage.getItem(QUEUE_KEY)) }; } catch { /* no storage */ }
}
const subscribe = (l: () => void) => { listeners.add(l); return () => { listeners.delete(l); }; };
const snapshot = () => { ensureLoaded(); return state; };

export function discardRun(clientId: string) {
  ensureLoaded();
  const gone = state.queue.find((x) => x.run.client_id === clientId);
  for (const id of Object.values(gone?.photos ?? {})) void idbStore.deletePhoto(id).catch(() => undefined);
  commit({ queue: state.queue.filter((x) => x.run.client_id !== clientId) });
}

async function flush(plantId: string, makeTicket: MakeTicket): Promise<void> {
  ensureLoaded();
  if (busy || typeof navigator === "undefined" || navigator.onLine === false) return;
  const ready = state.queue.filter((x) => x.status === "waiting").slice(0, 20);
  if (!ready.length) return;
  busy = true;
  try {
    const items = [];
    for (const q of ready) {
      const answers = { ...q.run.answers };
      for (const [cp, photoId] of Object.entries(q.photos)) {          // photos first: a round goes once they are on the server
        const blob = await idbStore.getPhoto(photoId).catch(() => null);
        if (blob && answers[cp]) answers[cp] = { ...answers[cp], photo_ref: (await transport.uploadPhoto(photoId, blob)).photo_ref };
      }
      items.push({ ...q.run, answers });
    }
    // The sample build judges the answers itself and has no upload step to fill photo_ref for a checkpoint without one.
    const results = await syncRuns(plantId, items, makeTicket);
    const stored = new Set(results.filter((r) => r.status !== "rejected").map((r) => r.client_id));
    for (const q of ready) if (stored.has(q.run.client_id)) for (const id of Object.values(q.photos)) void idbStore.deletePhoto(id).catch(() => undefined);
    commit({ queue: applyResults(state.queue, results), results: { ...state.results, ...Object.fromEntries(results.map((r) => [r.client_id, r])) }, sent: Date.now() });
  } catch (e) {
    if (!isRetryable(e)) {
      const msg = e instanceof ApiError ? e.message : "The server did not accept this.";
      const ids = new Set(ready.map((x) => x.run.client_id));
      commit({ queue: state.queue.map((x) => (ids.has(x.run.client_id) ? { ...x, status: "rejected" as const, error: msg } : x)) });
    }
  } finally { busy = false; }
}

export function useRoundOutbox(plantId: string | null, makeTicket: MakeTicket) {
  const s = useSyncExternalStore(subscribe, snapshot, () => EMPTY);
  const make = useRef(makeTicket);
  useEffect(() => { make.current = makeTicket; }, [makeTicket]);
  useEffect(() => {
    if (!plantId) return;
    const go = () => void flush(plantId, (t) => make.current(t));
    go();
    window.addEventListener("online", go);
    const timer = window.setInterval(go, 5000);
    return () => { window.removeEventListener("online", go); window.clearInterval(timer); };
  }, [plantId, s.queue.length]);
  return {
    ...s,
    add: (item: QueuedRun) => { ensureLoaded(); commit({ queue: enqueue(state.queue, item) }); },
  };
}

/** How many finished rounds still wait, for the floor home. */
export function useWaitingRounds(): number {
  return useSyncExternalStore(subscribe, () => snapshot().queue.length, () => 0);
}
