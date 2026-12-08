"use client";
import { useEffect, useRef, useState } from "react";

/** Calls `fn` now and every `ms` (an HMI screen is always visible, so no pause on hidden tabs). Keeps the last
 *  good data when a refresh fails and reports the error alongside, with the time of the last good refresh. */
export function useRefresh<T>(fn: (() => Promise<T>) | null, ms: number) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [updatedAt, setUpdatedAt] = useState<number | null>(null);
  const fnRef = useRef(fn);
  useEffect(() => { fnRef.current = fn; });
  const enabled = fn != null;

  useEffect(() => {
    if (!enabled) return;
    let alive = true;
    let busy = false;
    const tick = async () => {
      if (busy || !fnRef.current) return;
      busy = true;
      try {
        const d = await fnRef.current();
        if (alive) { setData(d); setError(null); setUpdatedAt(Date.now()); }
      } catch (e) {
        if (alive) setError(e);
      } finally {
        busy = false;
      }
    };
    tick();
    const t = setInterval(tick, ms);
    return () => { alive = false; clearInterval(t); };
  }, [enabled, ms]);
  return { data, error, updatedAt };
}
