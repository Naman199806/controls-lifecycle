"use client";
/** The floor app's offline queue as React state: loaded from IndexedDB, synced on load, when the device comes
 *  back online, every 20 s while anything waits, and right after each new log. One provider per floor screen. */
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { transport } from "./api";
import { idbStore } from "./idb";
import { discard, editQueued, enqueue, pendingCount, syncQueue, type QueuedLog } from "./queue";
import type { FloorLogIn, FloorLogOut } from "./types";

export type SyncStatus = "idle" | "syncing" | "offline";

interface FloorSync {
  queue: QueuedLog[];
  pending: number;
  status: SyncStatus;
  online: boolean;
  lastSent: number;
  conflicts: FloorLogOut[];
  add(item: QueuedLog, photo?: Blob): Promise<void>;
  edit(clientId: string, patch: Partial<FloorLogIn>): void;
  remove(clientId: string): void;
  sync(): Promise<void>;
  dismissConflicts(): void;
}

const Ctx = createContext<FloorSync | null>(null);

export function FloorSyncProvider({ children }: { children: ReactNode }) {
  const [queue, setQueue] = useState<QueuedLog[]>([]);
  const [status, setStatus] = useState<SyncStatus>("idle");
  const [online, setOnline] = useState(true);
  const [lastSent, setLastSent] = useState(0);
  const [conflicts, setConflicts] = useState<FloorLogOut[]>([]);
  const busy = useRef(false);
  const ref = useRef<QueuedLog[]>([]);

  const commit = useCallback((q: QueuedLog[]) => {
    ref.current = q;
    setQueue(q);
    void idbStore.save(q).catch(() => undefined);
  }, []);

  const sync = useCallback(async () => {
    if (busy.current || pendingCount(ref.current) === 0) return;
    if (typeof navigator !== "undefined" && navigator.onLine === false) { setStatus("offline"); return; }
    busy.current = true;
    setStatus("syncing");
    const snapshot = ref.current;
    try {
      const r = await syncQueue(snapshot, transport, idbStore);
      const added = ref.current.slice(snapshot.length);     // logged while this sync ran
      commit([...r.remaining, ...added]);
      if (r.conflicts.length) setConflicts((c) => [...c, ...r.conflicts]);
      if (r.sent + r.duplicates > 0) setLastSent(Date.now());
      setStatus(r.offline ? "offline" : "idle");
    } finally {
      busy.current = false;
    }
  }, [commit]);

  const add = useCallback(async (item: QueuedLog, photo?: Blob) => {
    if (photo && item.photoId) await idbStore.putPhoto(item.photoId, photo).catch(() => undefined);
    commit(await enqueue({ ...idbStore, save: async () => undefined }, ref.current, item));
    void sync();
  }, [commit, sync]);

  useEffect(() => {
    let live = true;
    void idbStore.load().then((q) => {
      if (!live) return;
      ref.current = q;
      setQueue(q);
      void sync();
    });
    const up = () => { setOnline(true); void sync(); };
    const down = () => { setOnline(false); setStatus("offline"); };
    // eslint-disable-next-line react-hooks/set-state-in-effect -- navigator is only readable after mount
    setOnline(navigator.onLine !== false);
    window.addEventListener("online", up);
    window.addEventListener("offline", down);
    const timer = window.setInterval(() => { if (pendingCount(ref.current)) void sync(); }, 20_000);
    return () => { live = false; window.removeEventListener("online", up); window.removeEventListener("offline", down); window.clearInterval(timer); };
  }, [sync]);

  const value = useMemo<FloorSync>(() => ({
    queue, pending: pendingCount(queue), status, online, lastSent, conflicts, add, sync,
    edit: (id, patch) => { commit(editQueued(ref.current, id, patch)); void sync(); },
    remove: (id) => commit(discard(ref.current, id)),
    dismissConflicts: () => setConflicts([]),
  }), [queue, status, online, lastSent, conflicts, add, sync, commit]);

  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function useFloorSync(): FloorSync {
  const v = useContext(Ctx);
  if (!v) throw new Error("useFloorSync needs FloorSyncProvider");
  return v;
}

// ---- "Start work": the job timer survives a reload and a lost connection ----

const START_KEY = "cl.floor.started.v1";

export function loadStarted(): Record<string, string> {
  try { return JSON.parse(window.localStorage.getItem(START_KEY) ?? "{}") ?? {}; } catch { return {}; }
}

export function setStarted(machineId: string, iso: string | null): void {
  const all = loadStarted();
  if (iso) all[machineId] = iso;
  else delete all[machineId];
  try { window.localStorage.setItem(START_KEY, JSON.stringify(all)); } catch { /* memory only */ }
}
