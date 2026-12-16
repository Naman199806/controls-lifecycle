"use client";
/**
 * The viewer's access, shared by the page guard (which loads it) and whatever draws menus. Brief 231 uses
 * `canOpen(pageKey)` / `useCanOpen()` from "@/features/access".
 */
import { useCallback, useSyncExternalStore } from "react";
import { canOpenIn, type AccessView } from "./logic";

let current: AccessView | null = null;
const listeners = new Set<() => void>();

export function setAccessView(view: AccessView | null): void {
  if (view === current) return;
  current = view;
  for (const l of listeners) l();
}

const subscribe = (l: () => void) => { listeners.add(l); return () => { listeners.delete(l); }; };

export const useAccessView = (): AccessView | null => useSyncExternalStore(subscribe, () => current, () => null);

/** Can the current viewer open this page key? True until that is known. */
export const canOpen = (pageKey: string): boolean => canOpenIn(current, pageKey);

/** `canOpen` that re-renders when the viewer changes. */
export function useCanOpen(): (pageKey: string) => boolean {
  const view = useAccessView();
  return useCallback((pageKey: string) => canOpenIn(view, pageKey), [view]);
}
