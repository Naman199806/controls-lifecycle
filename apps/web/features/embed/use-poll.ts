"use client";
import { useEffect, useRef, useState } from "react";

/** Load now, then every `ms` while the page is visible. Keeps the last good data on a failed refresh. */
export function usePoll<T>(fn: (() => Promise<T>) | null, ms: number) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<unknown>(null);
  const fnRef = useRef(fn);
  useEffect(() => { fnRef.current = fn; });
  const on = fn !== null;
  useEffect(() => {
    if (!on) return;
    let live = true;
    const run = () => {
      const f = fnRef.current;
      if (!f || (typeof document !== "undefined" && document.visibilityState === "hidden")) return;
      f().then((d) => { if (live) { setData(d); setError(null); } }, (e) => { if (live) setError(e); });
    };
    run();
    const t = window.setInterval(run, ms);
    return () => { live = false; window.clearInterval(t); };
  }, [on, ms]);
  return { data, error };
}
