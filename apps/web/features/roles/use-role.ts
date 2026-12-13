"use client";
/**
 * `useRole()` (brief 173): the signed-in person's role preference. Stable API, read by Home (173) and the guide (176):
 *
 *   const { role, chosen, setRole } = useRole();
 *
 * - `role`: the chosen role, else the one that fits the persona, else null (still loading).
 * - `chosen`: true once the person picked a role themselves (first-visit card or the switch on Home).
 * - `setRole(r)`: saves the choice and updates every user of the hook at once, with no reload.
 *
 * Stored in localStorage (`ROLE_KEY`): offline there is nowhere else, and the API has no per-user setting for it yet.
 */
import { useCallback, useSyncExternalStore } from "react";
import { usePersona } from "@/features/personas/persona-provider";
import { parseRole, ROLE_KEY, roleForPersona, type Role } from "./logic";

const listeners = new Set<() => void>();

function read(): Role | null {
  try { return typeof window === "undefined" ? null : parseRole(window.localStorage.getItem(ROLE_KEY)); }
  catch { return null; }
}

// A cached read keeps getSnapshot stable between changes (useSyncExternalStore compares by value, strings are fine).
function subscribe(fn: () => void) {
  listeners.add(fn);
  const onStorage = (e: StorageEvent) => { if (e.key === ROLE_KEY || e.key === null) fn(); };
  window.addEventListener("storage", onStorage);
  return () => { listeners.delete(fn); window.removeEventListener("storage", onStorage); };
}

export function saveRole(role: Role) {
  try { window.localStorage.setItem(ROLE_KEY, role); } catch { /* storage blocked: the choice lasts until reload */ memory = role; }
  listeners.forEach((fn) => fn());
}

let memory: Role | null = null;
const snapshot = () => read() ?? memory;

export function useRole(): { role: Role | null; chosen: boolean; setRole: (r: Role) => void } {
  const stored = useSyncExternalStore(subscribe, snapshot, () => null);
  const { persona } = usePersona();
  const setRole = useCallback((r: Role) => saveRole(r), []);
  return { role: stored ?? roleForPersona(persona), chosen: stored != null, setRole };
}
