/**
 * IndexedDB for the floor app: the offline queue, queued photos (Blobs), the last 50 machine cards and the
 * label tokens that point at them, so a scan works without signal. Falls back to memory where IndexedDB is
 * missing or refused (private mode), so logging never breaks.
 */
import { CACHE_MAX, pruneCache, type CacheEntry } from "./logic";
import { memoryStore, type FloorStore, type QueuedLog } from "./queue";
import type { FloorCard, Resolved } from "./types";

const DB = "cl-floor";
const VERSION = 1;
const STORES = ["queue", "photos", "cards", "tokens"] as const;
type StoreName = (typeof STORES)[number];

let opening: Promise<IDBDatabase | null> | null = null;

function open(): Promise<IDBDatabase | null> {
  if (opening) return opening;
  opening = new Promise((resolve) => {
    try {
      if (typeof indexedDB === "undefined") return resolve(null);
      const req = indexedDB.open(DB, VERSION);
      req.onupgradeneeded = () => {
        for (const s of STORES) if (!req.result.objectStoreNames.contains(s)) req.result.createObjectStore(s);
      };
      req.onsuccess = () => resolve(req.result);
      req.onerror = () => resolve(null);
      req.onblocked = () => resolve(null);
    } catch {
      resolve(null);
    }
  });
  return opening;
}

function run<T>(store: StoreName, mode: IDBTransactionMode, fn: (s: IDBObjectStore) => IDBRequest<T>): Promise<T | undefined> {
  return open().then((db) => new Promise<T | undefined>((resolve, reject) => {
    if (!db) return resolve(undefined);
    try {
      const tx = db.transaction(store, mode);
      const req = fn(tx.objectStore(store));
      tx.oncomplete = () => resolve(req.result);
      tx.onerror = () => reject(tx.error);
      tx.onabort = () => reject(tx.error);
    } catch (e) {
      reject(e);
    }
  }));
}

const get = <T>(s: StoreName, key: string) => run<T>(s, "readonly", (o) => o.get(key) as IDBRequest<T>);
const put = (s: StoreName, key: string, v: unknown) => run(s, "readwrite", (o) => o.put(v, key));
const del = (s: StoreName, key: string) => run(s, "readwrite", (o) => o.delete(key));
const all = <T>(s: StoreName) => run<T[]>(s, "readonly", (o) => o.getAll() as IDBRequest<T[]>);

const mem = memoryStore();
let usable: boolean | null = null;

export async function offlineStorageWorks(): Promise<boolean> {
  if (usable === null) usable = (await open()) !== null;
  return usable;
}

/** The queue and photos, in IndexedDB (memory if it is not available). */
export const idbStore: FloorStore = {
  async load() {
    if (!(await offlineStorageWorks())) return mem.load();
    return ((await get<QueuedLog[]>("queue", "q")) ?? []) as QueuedLog[];
  },
  async save(q) {
    if (!(await offlineStorageWorks())) return mem.save(q);
    await put("queue", "q", q);
  },
  async putPhoto(id, blob) {
    if (!(await offlineStorageWorks())) return mem.putPhoto(id, blob);
    await put("photos", id, blob);
  },
  async getPhoto(id) {
    if (!(await offlineStorageWorks())) return mem.getPhoto(id);
    return (await get<Blob>("photos", id)) ?? null;
  },
  async deletePhoto(id) {
    if (!(await offlineStorageWorks())) return mem.deletePhoto(id);
    await del("photos", id);
  },
};

// ---- card cache (last CACHE_MAX machines) ----

interface CachedCard { card: FloorCard; openedAt: number }
const memCards = new Map<string, CachedCard>();
const memTokens = new Map<string, Resolved>();

export async function cacheCard(card: FloorCard): Promise<void> {
  const entry: CachedCard = { card, openedAt: Date.now() };
  if (!(await offlineStorageWorks())) {
    memCards.set(card.machine.id, entry);
    return;
  }
  try {
    await put("cards", card.machine.id, entry);
    const cards = ((await all<CachedCard>("cards")) ?? []) as CachedCard[];
    const { drop } = pruneCache(cards.map((c): CacheEntry => ({ machineId: c.card.machine.id, openedAt: c.openedAt })), CACHE_MAX);
    for (const id of drop) await del("cards", id);
    if (drop.length) {
      const tokens = ((await run<IDBValidKey[]>("tokens", "readonly", (o) => o.getAllKeys())) ?? []) as string[];
      for (const k of tokens) {
        const r = await get<Resolved>("tokens", k);
        if (r && drop.includes(r.machine_id)) await del("tokens", k);
      }
    }
  } catch { /* quota: the card just is not saved */ }
}

export async function cachedCard(machineId: string): Promise<CachedCard | null> {
  if (!(await offlineStorageWorks())) return memCards.get(machineId) ?? null;
  try { return (await get<CachedCard>("cards", machineId)) ?? null; } catch { return null; }
}

/** Saved cards, opened most recently first (the "Recent machines" list). */
export async function recentCards(): Promise<CachedCard[]> {
  const list = (await offlineStorageWorks())
    ? (((await all<CachedCard>("cards").catch(() => [])) ?? []) as CachedCard[])
    : [...memCards.values()];
  return list.sort((a, b) => b.openedAt - a.openedAt);
}

export async function cacheToken(token: string, r: Resolved): Promise<void> {
  if (!(await offlineStorageWorks())) { memTokens.set(token, r); return; }
  try { await put("tokens", token, r); } catch { /* not saved */ }
}

export async function cachedToken(token: string): Promise<Resolved | null> {
  if (!(await offlineStorageWorks())) return memTokens.get(token) ?? null;
  try { return (await get<Resolved>("tokens", token)) ?? null; } catch { return null; }
}

/** A revoked label must not keep opening the machine from the cache. */
export async function forgetToken(token: string): Promise<void> {
  memTokens.delete(token);
  if (await offlineStorageWorks()) await del("tokens", token).catch(() => undefined);
}
