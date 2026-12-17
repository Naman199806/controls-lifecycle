"use client";
/** Saved views, what is applied now, and the server's list extras. The browser demo keeps views in this browser. */
import { useCallback, useEffect, useMemo, useState, useSyncExternalStore } from "react";
import { SERVER_MODE } from "../tickets/server-store";
import * as server from "./api";
import { COLUMNS, NO_PRESET, readConfig, type Column, type Preset, type TicketView, type ViewConfig } from "./logic";

const VIEWS = "racklore.ticketviews.v1";
const CURRENT = "racklore.ticketviews.current.v1";
const listeners = new Set<() => void>();
const memory = new Map<string, string>();
const get = (key: string) => { try { return memory.get(key) ?? window.localStorage.getItem(key) ?? ""; } catch { return memory.get(key) ?? ""; } };
const put = (key: string, value: string) => {
  try { window.localStorage.setItem(key, value); memory.delete(key); } catch { memory.set(key, value); }
  listeners.forEach((f) => f());
};
const subscribe = (cb: () => void) => { listeners.add(cb); window.addEventListener("storage", cb); return () => { listeners.delete(cb); window.removeEventListener("storage", cb); }; };
const useStored = (key: string) => useSyncExternalStore(subscribe, () => get(key), () => "");

const readLocal = (raw: string): TicketView[] => {
  try {
    const v = JSON.parse(raw) as TicketView[];
    return v.filter((x) => typeof x?.id === "string" && typeof x?.name === "string")
      .map((x) => ({ id: x.id, name: x.name.slice(0, 60), scope: x.scope === "team" ? "team" : "personal", mine: true, config: readConfig(x.config) }));
  } catch { return []; }
};

export function useTicketViews() {
  const raw = useStored(VIEWS);
  const local = useMemo(() => readLocal(raw), [raw]);
  const [remote, setRemote] = useState<TicketView[] | null>(null);
  const [error, setError] = useState("");
  const fail = (e: unknown) => setError(e instanceof Error ? e.message : "That did not work.");
  const reload = useCallback(() => server.listViews().then(setRemote, (e) => { setRemote([]); fail(e); }), []);
  useEffect(() => { if (SERVER_MODE) void reload(); }, [reload]);

  const views = SERVER_MODE ? remote ?? [] : local;
  const save = useCallback(async (name: string, scope: TicketView["scope"], config: ViewConfig) => {
    setError("");
    try {
      if (SERVER_MODE) { await server.saveView(name, scope, config); await reload(); return; }
      const id = globalThis.crypto?.randomUUID?.() ?? `${Date.now()}`;
      put(VIEWS, JSON.stringify([...readLocal(get(VIEWS)).filter((v) => v.name.toLowerCase() !== name.trim().toLowerCase()), { id, name: name.trim(), scope, mine: true, config }]));
    } catch (e) { fail(e); }
  }, [reload]);
  const remove = useCallback(async (id: string) => {
    setError("");
    try {
      if (SERVER_MODE) { await server.deleteView(id); await reload(); return; }
      put(VIEWS, JSON.stringify(readLocal(get(VIEWS)).filter((v) => v.id !== id)));
    } catch (e) { fail(e); }
  }, [reload]);
  return { ready: !SERVER_MODE || remote !== null, views, save, remove, error };
}

export interface Current { preset: Preset; columns: Column[] }

/** The view's extra conditions and columns, kept beside the filters so they are still there tomorrow. */
export function useCurrentView(): [Current, (c: Current) => void] {
  const raw = useStored(CURRENT);
  const current = useMemo<Current>(() => {
    if (!raw) return { preset: NO_PRESET, columns: [...COLUMNS] };
    try { const c = readConfig(JSON.parse(raw)); return { preset: c.preset, columns: c.columns }; } catch { return { preset: NO_PRESET, columns: [...COLUMNS] }; }
  }, [raw]);
  return [current, useCallback((c: Current) => put(CURRENT, JSON.stringify(c)), [])];
}

/** Department SLA timers and linked stops (signed in only; the demo reads them off the ticket). */
export function useListExtras(changed: unknown): Map<string, server.Extra> {
  const [extras, setExtras] = useState<Map<string, server.Extra>>(new Map());
  useEffect(() => {
    if (!SERVER_MODE) return;
    let live = true;
    server.listExtras().then((m) => { if (live) setExtras(m); }, () => { /* the list still reads without them */ });
    return () => { live = false; };
  }, [changed]);
  return extras;
}
