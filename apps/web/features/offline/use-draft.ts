"use client";
/** Keep what someone typed when a save fails (brief 188). Drop-in for useState on a form field or object:
 *  the value survives a failed save, a route error and a reload; call `clear()` after a save succeeds. */
import { useCallback, useEffect, useState } from "react";

const PREFIX = "draft:";

export function readDraft<T>(key: string, fallback: T, storage: Pick<Storage, "getItem"> | undefined = safeStorage()): T {
  try {
    const raw = storage?.getItem(PREFIX + key);
    return raw == null ? fallback : (JSON.parse(raw) as T);
  } catch {
    return fallback;
  }
}

function safeStorage(): Storage | undefined {
  try {
    return typeof window === "undefined" ? undefined : window.sessionStorage;
  } catch {
    return undefined;
  }
}

export function useDraft<T>(key: string, initial: T): [T, (v: T) => void, () => void] {
  const [value, setValue] = useState<T>(initial);
  // Read after mount so server and first client render agree.
  useEffect(() => {
    const saved = readDraft<T | undefined>(key, undefined);
    // eslint-disable-next-line react-hooks/set-state-in-effect
    if (saved !== undefined) setValue(saved);
  }, [key]);
  const set = useCallback((v: T) => {
    setValue(v);
    try { safeStorage()?.setItem(PREFIX + key, JSON.stringify(v)); } catch { /* storage full or blocked */ }
  }, [key]);
  const clear = useCallback(() => {
    setValue(initial);
    try { safeStorage()?.removeItem(PREFIX + key); } catch { /* ignore */ }
  }, [key, initial]);
  return [value, set, clear];
}
