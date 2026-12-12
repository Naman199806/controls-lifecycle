/** Sample data created in this tab survives a full page load (sessionStorage). Mock mode only; never plant records.
 *  Every create flow opens the new page with a full load (lib/open-created.ts), which drops in-memory mocks. */
export function loadSession<T>(key: string): T | null {
  try {
    if (typeof window === "undefined") return null;
    const raw = window.sessionStorage.getItem(key);
    return raw ? (JSON.parse(raw) as T) : null;
  } catch { return null; }
}

export function saveSession(key: string, value: unknown): void {
  try { if (typeof window !== "undefined") window.sessionStorage.setItem(key, JSON.stringify(value)); } catch { /* storage off or full */ }
}
