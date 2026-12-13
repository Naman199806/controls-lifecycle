"use client";
/**
 * `useRole()` (brief 173, 183): the signed-in person's role. The persona is the single source of truth (the same
 * thing under another name: line owner = engineer), so this reads and writes it:
 *
 *   const { role, chosen, setRole } = useRole();
 *
 * - `role`: the persona's role, or null while the profile is loading.
 * - `chosen`: true once the person picked it themselves (first-visit card or the sidebar's Role control).
 * - `setRole(r)`: saves the persona and updates every user of the hook at once, with no reload.
 *
 * The old separate preference (`rl.role.v1`) is moved into the persona once, by the persona provider.
 */
import { useCallback } from "react";
import { usePersona } from "@/features/personas/persona-provider";
import { personaForRole, roleForPersona, type Role } from "./logic";

export function useRole(): { role: Role | null; chosen: boolean; setRole: (r: Role) => void } {
  const { persona, profile, setPersona } = usePersona();
  const setRole = useCallback((r: Role) => { void setPersona(personaForRole(r)); }, [setPersona]);
  return { role: roleForPersona(persona), chosen: profile?.persona_source === "chosen", setRole };
}
