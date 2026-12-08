"use client";
import { useEffect, useRef, useState } from "react";

/** Calls `fn` now and then every `ms` while the tab is visible. Hidden tab: no requests; on return it
 *  refreshes at once. Keeps the last good data when a poll fails and reports the error alongside. */
export function usePoll<T>(fn: () => Promise<T>, ms: number, deps: unknown[]) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [paused, setPaused] = useState(() => typeof document !== "undefined" && document.visibilityState === "hidden");
  const [updatedAt, setUpdatedAt] = useState<number | null>(null);
  const fnRef = useRef(fn);
  useEffect(() => { fnRef.current = fn; });
  const key = JSON.stringify(deps);

  useEffect(() => {
    let alive = true;
    let timer: ReturnType<typeof setTimeout> | null = null;
    let inFlight = false;
    const hidden = () => typeof document !== "undefined" && document.visibilityState === "hidden";

    const schedule = () => {
      if (timer) clearTimeout(timer);
      timer = hidden() ? null : setTimeout(tick, ms);
    };
    const tick = async () => {
      if (!alive || inFlight || hidden()) return;
      inFlight = true;
      try {
        const d = await fnRef.current();
        if (alive) { setData(d); setError(null); setUpdatedAt(Date.now()); }
      } catch (e) {
        if (alive) setError(e);
      } finally {
        inFlight = false;
        if (alive) schedule();
      }
    };
    const onVisibility = () => {
      setPaused(hidden());
      if (hidden()) { if (timer) clearTimeout(timer); timer = null; }
      else void tick();
    };
    void tick();
    document.addEventListener("visibilitychange", onVisibility);
    return () => {
      alive = false;
      if (timer) clearTimeout(timer);
      document.removeEventListener("visibilitychange", onVisibility);
    };
  }, [key, ms]);

  return { data, error, paused, updatedAt };
}
