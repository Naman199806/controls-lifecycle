"use client";
/** The offline queue as one store for the whole page (brief 294): loaded from the device on first use, sent when the
 *  connection returns, every 15 s while anything waits, and right after each new item. Components that own the
 *  data (my work, the handover) register the handler for their kind while they are on screen. */
import { translator } from "@/lib/i18n";
import { currentLocale } from "@/lib/i18n/use-locale";
import { useEffect, useRef, useSyncExternalStore } from "react";
import { dismiss as dismissItem, enqueue as enqueueItem, flush, type Handler, type Handlers, type OfflineItem, type OfflineKind } from "./queue";
import { deviceQueueStore } from "./store";

interface State { items: OfflineItem[]; loaded: boolean; sentAt: number; storageError: boolean }
let state: State = { items: [], loaded: false, sentAt: 0, storageError: false };
const handlers: Handlers = {};
const registered: Partial<Record<OfflineKind, Set<Handler>>> = {};
const listeners = new Set<() => void>();
let loading: Promise<void> | null = null;
let busy = false;
let timer: number | null = null;

const emit = () => listeners.forEach((l) => l());
function set(patch: Partial<State>) { state = { ...state, ...patch }; emit(); }

function load(): Promise<void> {
  if (loading) return loading;
  loading = deviceQueueStore.load().then((items) => {
    // Anything added before the load finished is kept.
    const known = new Set(items.map((x) => x.id));
    set({ items: [...items, ...state.items.filter((x) => !known.has(x.id))], loaded: true });
    void sendNow();
  }, () => set({ loaded: true }));
  return loading;
}

export async function sendNow(): Promise<void> {
  if (busy || typeof navigator === "undefined" || navigator.onLine === false) return;
  if (!state.items.some((x) => x.status === "waiting")) return;
  busy = true;
  try {
    const snapshotIds = new Set(state.items.map((x) => x.id));
    const r = await flush(state.items, handlers, deviceQueueStore, translator(currentLocale()));
    const added = state.items.filter((x) => !snapshotIds.has(x.id));        // queued while sending
    set({ items: [...r.items, ...added], sentAt: r.sent ? Date.now() : state.sentAt });
  } finally { busy = false; }
}

/** Put an item on the device first; only then does the caller say "waiting to send". Throws if the device refused to store it. */
export async function queueOffline(item: OfflineItem): Promise<void> {
  try {
    const next = await enqueueItem(deviceQueueStore, state.items, item);
    set({ items: next, storageError: false });
  } catch (e) {
    set({ storageError: true });
    throw e;
  }
  void sendNow();
}

export async function dismissOffline(id: string): Promise<void> {
  set({ items: await dismissItem(deviceQueueStore, state.items, id) });
}

function start() {
  if (timer !== null || typeof window === "undefined") return;
  window.addEventListener("online", () => { void sendNow(); });
  timer = window.setInterval(() => { void sendNow(); }, 15_000);
}

function subscribe(l: () => void) {
  start();
  listeners.add(l);
  void load();
  return () => { listeners.delete(l); };
}
const EMPTY: State = { items: [], loaded: false, sentAt: 0, storageError: false };
const snap = () => state;
const server = () => EMPTY;

export function useOfflineQueue(): State {
  return useSyncExternalStore(subscribe, snap, server);
}

/** Say how to send one kind while this component is mounted. Latest function wins; sending is tried again right away. */
export function useOfflineHandler(kind: OfflineKind, fn: Handler): void {
  const ref = useRef(fn);
  useEffect(() => { ref.current = fn; });
  useEffect(() => {
    const h: Handler = (item) => ref.current(item);
    const set = (registered[kind] ??= new Set());
    set.add(h);
    // Several screens may handle one kind (the handover editor signs, the handover view acknowledges): the first that does not skip sends it.
    handlers[kind] = async (item) => {
      for (const f of registered[kind] ?? []) { if ((await f(item)) !== "skip") return; }
      return "skip";
    };
    void load().then(() => sendNow());
    return () => { set.delete(h); if (!set.size) delete handlers[kind]; };
  }, [kind]);
}

/** For tests of the wiring only. */
export function resetOfflineQueueForTest() { state = { items: [], loaded: false, sentAt: 0, storageError: false }; loading = null; }
