"use client";
/**
 * Who is looking (brief 104): the caller's persona and home line for the active tenant, for the shell (sidebar,
 * landing) and pages (density). UI shaping only: permissions stay the API's. While loading, persona is null and
 * the shell shows the full sidebar. If /me/profile cannot answer, the persona comes from the tenant role and this
 * browser's own choice, so switching still works.
 */
import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from "react";
import { useTenant } from "@/features/tenants/tenant-provider";
import { useFrameData } from "@/components/shell/frame-data";
import { fallbackProfile, getMyProfile, resetMyProfile, setFallback, setMyLines as saveMyLines, setMyProfile } from "./api";
import { migratedPersona, ROLE_KEY } from "@/features/roles/logic";
import { isAdminRole, type Persona, type Profile } from "./logic";

interface PersonaState {
  profile: Profile | null;
  persona: Persona | null;
  homeLineId: string | null;
  /** Tenant owner/admin; null when unknown (dev mode, API key): the shell then keeps Settings visible. */
  admin: boolean | null;
  setPersona: (p: Persona) => Promise<void>;
  setHomeLine: (lineId: string | null) => Promise<void>;
  /** Pick the lines I own (Settings › My lines, first login). */
  setMyLines: (lineIds: string[]) => Promise<void>;
  reset: () => Promise<void>;
}

const Ctx = createContext<PersonaState>({
  profile: null, persona: null, homeLineId: null, admin: null,
  setPersona: async () => {}, setHomeLine: async () => {}, setMyLines: async () => {}, reset: async () => {},
});

export function PersonaProvider({ children }: { children: ReactNode }) {
  const { active, userId } = useTenant();
  const role = active?.role ?? null;
  const [profile, setProfile] = useState<Profile | null>(null);
  const [offline, setOffline] = useState(false);

  const data = useFrameData();
  useEffect(() => {
    if (!data) return;
    let live = true;
    getMyProfile().then(
      (p) => { if (live) { setProfile(p); setOffline(false); } },
      () => { if (live) { setProfile(fallbackProfile(userId, role)); setOffline(true); } },
    );
    return () => { live = false; };
  }, [data, userId, role, active?.id]);

  const update = useCallback(async (patch: { persona?: Persona; home_line_id?: string | null }) => {
    if (offline) { setProfile(setFallback(userId, role, patch)); return; }
    try { setProfile(await setMyProfile(patch)); }
    catch { setOffline(true); setProfile(setFallback(userId, role, patch)); }
  }, [offline, userId, role]);

  // Brief 183: the old separate role preference moves into the persona once, then the key is gone.
  const migrated = useRef(false);
  useEffect(() => {
    if (!profile || migrated.current) return;
    migrated.current = true;
    let raw: string | null = null;
    try { raw = window.localStorage.getItem(ROLE_KEY); } catch { return; }
    const p = migratedPersona(raw);
    if (raw == null) return;
    try { window.localStorage.removeItem(ROLE_KEY); } catch { /* blocked storage: nothing to clean */ }
    if (p && (p !== profile.persona || profile.persona_source !== "chosen")) queueMicrotask(() => { void update({ persona: p }); });
  }, [profile, update]);

  const setPersona = useCallback((p: Persona) => update({ persona: p }), [update]);
  const setHomeLine = useCallback((lineId: string | null) => update({ home_line_id: lineId }), [update]);
  const setMyLines = useCallback(async (ids: string[]) => {
    if (offline) { setProfile(setFallback(userId, role, { lines: ids })); return; }
    try { setProfile(await saveMyLines(ids)); }
    catch { setOffline(true); setProfile(setFallback(userId, role, { lines: ids })); }
  }, [offline, userId, role]);
  const reset = useCallback(async () => {
    if (offline) { setProfile(setFallback(userId, role, null)); return; }
    setProfile(await resetMyProfile());
  }, [offline, userId, role]);

  const admin = role ? isAdminRole(role) : profile && !offline ? isAdminRole(profile.tenant_role) : null;
  return (
    <Ctx.Provider value={{ profile, persona: profile?.persona ?? null, homeLineId: profile?.home_line_id ?? null, admin, setPersona, setHomeLine, setMyLines, reset }}>
      {children}
    </Ctx.Provider>
  );
}

export const usePersona = () => useContext(Ctx);
