/**
 * The demo's own browser state (mock mode only): what "Reset demo" clears, and the Home the tour starts on.
 * Pure helpers over a Storage-like object so they are unit-tested. Nothing here talks to an API or the plant.
 */

/** Keys the offline demo keeps in localStorage / sessionStorage (mock data, choices, the tour's "seen" flag). */
export const DEMO_KEY_PREFIXES = ["cl.", "racklore.", "rl."] as const;
/** The demo user's persona and home line (features/personas: PERSONA_STORAGE_KEY). */
export const DEMO_PROFILE_KEY = "cl.persona.v1";

type KeyStore = Pick<Storage, "length" | "key" | "removeItem">;

export function isDemoKey(key: string): boolean {
  return DEMO_KEY_PREFIXES.some((p) => key.startsWith(p));
}

/** Remove every demo key from each store. Returns how many were removed; a store that throws is skipped. */
export function clearDemoState(stores: (KeyStore | undefined)[]): number {
  let removed = 0;
  for (const st of stores) {
    if (!st) continue;
    try {
      const keys: string[] = [];
      for (let i = 0; i < st.length; i++) {
        const k = st.key(i);
        if (k != null && isDemoKey(k)) keys.push(k);
      }
      for (const k of keys) { st.removeItem(k); removed += 1; }
    } catch {
      /* storage blocked: nothing to clear there */
    }
  }
  return removed;
}

interface StoredProfile { persona?: string; home_line_id?: string | null; lines?: unknown; auto?: boolean }

/**
 * The tour starts on Home showing the line cockpit (brief 123 / #158), which Home renders for an engineer with a
 * home line. Returns the profile JSON to store so the demo user is that engineer on `lineId`, keeping their other
 * choices (picked lines), or null when the stored profile already is.
 */
export function demoHomeProfile(raw: string | null, lineId: string): string | null {
  let cur: StoredProfile = {};
  try {
    const v = raw && raw.length <= 2000 ? JSON.parse(raw) : null;
    if (v && typeof v === "object" && !Array.isArray(v)) cur = v as StoredProfile;
  } catch { /* unreadable: replace it */ }
  if (cur.persona === "engineer" && cur.home_line_id === lineId) return null;
  // auto: the demo's starting persona, not a pick, so Home stays the line cockpit the tour points at (brief 183).
  return JSON.stringify({ ...cur, persona: "engineer", home_line_id: lineId, auto: true });
}
