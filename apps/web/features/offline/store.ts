"use client";
/** Durable storage for the offline queue and the page snapshots: IndexedDB, then localStorage, then memory (private mode),
 *  so a queued item survives a reload and a phone restart wherever the browser allows it, and logging never breaks. */
import { memoryQueueStore, parseQueue, type OfflineItem, type QueueStore } from "./queue";
import { validSnapshot, type Snapshot } from "./snapshot";

const DB = "racklore-offline";
const STORES = ["queue", "snapshots"] as const;
type StoreName = (typeof STORES)[number];
const LS_QUEUE = "racklore.offline.queue.v1";
const LS_SNAP = (k: string) => `racklore.offline.snap.v1:${k}`;

let opening: Promise<IDBDatabase | null> | null = null;
function open(): Promise<IDBDatabase | null> {
  if (opening) return opening;
  opening = new Promise((resolve) => {
    try {
      if (typeof indexedDB === "undefined") return resolve(null);
      const req = indexedDB.open(DB, 1);
      req.onupgradeneeded = () => { for (const s of STORES) if (!req.result.objectStoreNames.contains(s)) req.result.createObjectStore(s); };
      req.onsuccess = () => resolve(req.result);
      req.onerror = () => resolve(null);
      req.onblocked = () => resolve(null);
    } catch { resolve(null); }
  });
  return opening;
}

async function idb<T>(store: StoreName, mode: IDBTransactionMode, fn: (s: IDBObjectStore) => IDBRequest<T>): Promise<{ ok: true; value: T } | { ok: false }> {
  const db = await open();
  if (!db) return { ok: false };
  return new Promise((resolve, reject) => {
    try {
      const tx = db.transaction(store, mode);
      const req = fn(tx.objectStore(store));
      tx.oncomplete = () => resolve({ ok: true, value: req.result });
      tx.onerror = () => reject(tx.error);
      tx.onabort = () => reject(tx.error);
    } catch (e) { reject(e); }
  });
}

const mem = memoryQueueStore();
const memSnaps = new Map<string, Snapshot<unknown>>();
const ls = (): Storage | null => { try { return typeof window === "undefined" ? null : window.localStorage; } catch { return null; } };

export const deviceQueueStore: QueueStore = {
  async load() {
    try {
      const r = await idb<unknown>("queue", "readonly", (o) => o.get("q") as IDBRequest<unknown>);
      if (r.ok) return parseQueue(r.value);
    } catch { /* fall through */ }
    try { const raw = ls()?.getItem(LS_QUEUE); if (raw) return parseQueue(JSON.parse(raw)); } catch { /* fall through */ }
    return mem.load();
  },
  async save(q: OfflineItem[]) {
    await mem.save(q);
    try {
      const r = await idb("queue", "readwrite", (o) => o.put(q, "q"));
      if (r.ok) return;
    } catch { /* fall through */ }
    try { ls()?.setItem(LS_QUEUE, JSON.stringify(q)); } catch { /* memory only */ }
  },
};

export async function saveSnapshot<T>(key: string, snap: Snapshot<T>): Promise<void> {
  memSnaps.set(key, snap);
  try { const r = await idb("snapshots", "readwrite", (o) => o.put(snap, key)); if (r.ok) return; } catch { /* fall through */ }
  try { ls()?.setItem(LS_SNAP(key), JSON.stringify(snap)); } catch { /* too big: memory only */ }
}

export async function loadSnapshot<T>(key: string): Promise<Snapshot<T> | null> {
  try {
    const r = await idb<unknown>("snapshots", "readonly", (o) => o.get(key) as IDBRequest<unknown>);
    if (r.ok) return validSnapshot<T>(r.value);
  } catch { /* fall through */ }
  try { const raw = ls()?.getItem(LS_SNAP(key)); if (raw) return validSnapshot<T>(JSON.parse(raw)); } catch { /* fall through */ }
  return validSnapshot<T>(memSnaps.get(key));
}

/** Forget everything this device kept: the queue, the page snapshots and the saved pages. For sign-out on a shared phone. */
export async function clearOfflineData(): Promise<void> {
  memSnaps.clear();
  await mem.save([]);
  try { await idb("queue", "readwrite", (o) => o.clear()); await idb("snapshots", "readwrite", (o) => o.clear()); } catch { /* nothing to clear */ }
  try {
    const l = ls();
    if (l) for (const k of Object.keys(l)) if (k.startsWith("racklore.offline.")) l.removeItem(k);
  } catch { /* ignore */ }
  try { for (const k of await caches.keys()) if (k.startsWith("floor-")) await caches.delete(k); } catch { /* no cache API */ }
}
