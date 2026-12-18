"use client";
import { withFailure } from "@/lib/api/failure-mode";
import { useEffect, useRef, useState } from "react";

/** Loads data on mount and whenever `deps` change; `reload()` refetches after a change. */
export function useLoad<T>(fn: () => Promise<T>, deps: unknown[]) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [tick, setTick] = useState(0);
  const fnRef = useRef(fn);
  useEffect(() => { fnRef.current = fn; });
  const key = JSON.stringify(deps);
  useEffect(() => {
    let live = true;
    withFailure(() => fnRef.current()).then((d) => { if (live) { setData(d); setError(null); } }, (e) => { if (live) setError(e); });
    return () => { live = false; };
  }, [key, tick]);
  return { data, error, reload: () => setTick((t) => t + 1), setData };
}
