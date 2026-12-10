"use client";
import { useCallback, useSyncExternalStore } from "react";
import { getInitialServerStatus, getServerStatus, subscribeServerStatus, type ServerStatus } from "@/lib/api";

/** The shared server status (brief 151), re-rendering when any request changes it. */
export function useServerStatus(): ServerStatus {
  return useSyncExternalStore(subscribeServerStatus, getServerStatus, getInitialServerStatus);
}

// One clock shared by every subscriber. 0 until the first subscriber mounts (and on the server), so
// rendering never reads Date.now() (Next.js prerendering rejects it).
let clockNow = 0;
const getClock = () => clockNow;
const getServerClock = () => 0;

/** Current time (ms), refreshed every `everyMs`, for "last sync" and the wake progress. */
export function useNow(everyMs: number): number {
  const subscribe = useCallback((notify: () => void) => {
    clockNow = Date.now();
    notify();
    const t = setInterval(() => {
      clockNow = Date.now();
      notify();
    }, everyMs);
    return () => clearInterval(t);
  }, [everyMs]);
  return useSyncExternalStore(subscribe, getClock, getServerClock);
}
