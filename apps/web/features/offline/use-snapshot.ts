"use client";
/** Keep the last good data of a page on the device (brief 294), and give it back when the network is gone.
 *  `useSnapshot(key, data)`: pass the live data (null while loading or failed); get the data to show, when it was
 *  last fresh (`savedAt`), and whether it is the saved copy from an earlier visit. */
import { useEffect, useState } from "react";
import { useOnline } from "./offline-bar";
import { makeSnapshot } from "./snapshot";
import { loadSnapshot, saveSnapshot } from "./store";

export function useSnapshot<T>(key: string, live: T | null | undefined): { data: T | null; savedAt: string | null; fromSaved: boolean } {
  const online = useOnline();
  const [saved, setSaved] = useState<{ data: T; savedAt: string } | null>(null);
  const [freshAt, setFreshAt] = useState<string | null>(null);
  useEffect(() => {
    if (live == null) return;
    const s = makeSnapshot(live);
    // While offline the data on screen is not getting newer: keep the time it was last fresh.
    if (online) setFreshAt(s.savedAt);                                  // eslint-disable-line react-hooks/set-state-in-effect
    if (online) void saveSnapshot(key, s).catch(() => undefined);
  }, [key, live, online]);
  useEffect(() => {
    if (live != null && freshAt) return;
    let go = true;
    void loadSnapshot<T>(key).then((s) => { if (go && s) setSaved(s); });
    return () => { go = false; };
  }, [key, live, freshAt]);
  if (live != null) return { data: live, savedAt: freshAt ?? saved?.savedAt ?? null, fromSaved: false };
  return { data: saved?.data ?? null, savedAt: saved?.savedAt ?? null, fromSaved: !!saved };
}
