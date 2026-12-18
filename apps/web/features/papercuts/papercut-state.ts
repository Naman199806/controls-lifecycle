"use client";
/** Tiny shared state for the papercut dialog (brief 264): is it open, and which mounted host is the one that acts. */
import { useEffect, useId, useSyncExternalStore } from "react";

const listeners = new Set<() => void>();
const emit = () => listeners.forEach((f) => f());
const subscribe = (cb: () => void) => { listeners.add(cb); return () => { listeners.delete(cb); }; };

let open = false;
export const openPapercut = () => { open = true; emit(); };
export const closePapercut = () => { open = false; emit(); };
export const usePapercutOpen = () => useSyncExternalStore(subscribe, () => open, () => false);

/**
 * The shell mounts one host; a page that carries its own (for example /papercuts) must not double it. Hosts register
 * here and only the first registered one acts, so there is never more than one dialog or shortcut listener, and when
 * the page's host leaves the shell's takes over.
 */
let hosts: string[] = [];
const owner = () => hosts[0] ?? "";
export function useHostOwner(): boolean {
  const id = useId();
  useEffect(() => { hosts = [...hosts, id]; emit(); return () => { hosts = hosts.filter((h) => h !== id); emit(); }; }, [id]);
  return useSyncExternalStore(subscribe, owner, () => "") === id;
}
