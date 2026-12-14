"use client";
/**
 * `useAppRole()` (brief 200): like `useRole()` but with Quality and Controls too. Those two have no persona value on the
 * server yet: they are saved as the engineer persona and remembered in this browser, so a person who picks one keeps it
 * on this device. Same shape as `useRole()`, so the shell can switch to it with one line (see the PR's integration notes).
 */
import { useCallback, useSyncExternalStore } from "react";
import { usePersona } from "@/features/personas/persona-provider";
import { appRoleForPersona, EXTRA_ROLE_KEY, isExtraRole, personaForAppRole, type AppRole } from "./logic";

const listeners = new Set<() => void>();
const read = (): string => { try { return window.localStorage.getItem(EXTRA_ROLE_KEY) ?? ""; } catch { return ""; } };
const subscribe = (cb: () => void) => { listeners.add(cb); window.addEventListener("storage", cb); return () => { listeners.delete(cb); window.removeEventListener("storage", cb); }; };
function remember(r: string) {
  try { if (r) window.localStorage.setItem(EXTRA_ROLE_KEY, r); else window.localStorage.removeItem(EXTRA_ROLE_KEY); } catch { /* private mode: lasts until reload */ }
  listeners.forEach((f) => f());
}

export function useAppRole(): { role: AppRole | null; chosen: boolean; setRole: (r: AppRole) => void } {
  const { persona, profile, setPersona } = usePersona();
  const extra = useSyncExternalStore(subscribe, read, () => "");
  const setRole = useCallback((r: AppRole) => {
    remember(isExtraRole(r) ? r : "");
    void setPersona(personaForAppRole(r));
  }, [setPersona]);
  return { role: appRoleForPersona(persona, extra), chosen: profile?.persona_source === "chosen", setRole };
}
