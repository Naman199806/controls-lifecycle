"use client";
/** Holds the offline queue and syncs it: on load, when the phone comes back online, every 20 s while
 *  anything is pending, and right after each new action. */
import { useCallback, useEffect, useRef, useState } from "react";
import { transport } from "./api";
import { enqueue, loadQueue, pendingCount, safeStorage, saveQueue, syncQueue, type QueueOp, type Rejected } from "./queue";

export type SyncStatus = "idle" | "syncing" | "offline";

export function useSync() {
  const [queue, setQueue] = useState<QueueOp[]>([]);
  const [status, setStatus] = useState<SyncStatus>("idle");
  const [rejected, setRejected] = useState<Rejected[]>([]);
  const busy = useRef(false);
  const queueRef = useRef<QueueOp[]>([]);

  const commit = useCallback((q: QueueOp[]) => {
    queueRef.current = q;
    saveQueue(safeStorage(), q);
    setQueue(q);
  }, []);

  const sync = useCallback(async () => {
    if (busy.current || queueRef.current.length === 0) return;
    busy.current = true;
    setStatus("syncing");
    const snapshot = queueRef.current;
    try {
      const r = await syncQueue(snapshot, transport);
      // Keep anything queued while this sync ran.
      const added = queueRef.current.slice(snapshot.length);
      commit([...r.remaining, ...added]);
      if (r.rejected.length) setRejected((x) => [...x, ...r.rejected]);
      setStatus(r.offline ? "offline" : "idle");
    } finally {
      busy.current = false;
    }
  }, [commit]);

  const add = useCallback((ops: QueueOp[]) => {
    commit(enqueue(null, queueRef.current, ops));
    void sync();
  }, [commit, sync]);

  useEffect(() => {
    const q = loadQueue(safeStorage());
    queueRef.current = q;
    // localStorage is only readable after mount.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setQueue(q);
    void sync();
    const online = () => void sync();
    window.addEventListener("online", online);
    const timer = window.setInterval(() => { if (queueRef.current.length) void sync(); }, 20_000);
    return () => { window.removeEventListener("online", online); window.clearInterval(timer); };
  }, [sync]);

  return { queue, pending: pendingCount(queue), status, rejected, add, sync, dismissRejected: () => setRejected([]) };
}
