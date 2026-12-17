/**
 * Brief 239: the viewer's access, cached for the browser session so a page need not wait for `/access/me` again. Keyed
 * by user and company. It only shapes what is shown, is refreshed on every visit, and the server still decides.
 */
import type { AccessView } from "./logic";

const PREFIX = "rl.access.cache.v1:";
type Store = Pick<Storage, "getItem" | "setItem"> | null;

export function createViewCache(fetchView: () => Promise<AccessView>, storage: () => Store) {
  const known = new Map<string, AccessView | null>();
  const inFlight = new Map<string, Promise<AccessView>>();
  const listeners = new Set<() => void>();

  function read(who: string): AccessView | null {
    if (!known.has(who)) {
      let found: AccessView | null = null;
      try {
        const v = JSON.parse(storage()?.getItem(PREFIX + who) ?? "null") as AccessView | null;
        if (v && typeof v === "object" && v.pages && v.departments) found = v;
      } catch { /* blocked or broken storage: ask the server */ }
      known.set(who, found);
    }
    return known.get(who) ?? null;
  }

  /** Ask the server. Callers asking at once share one request. */
  function load(who: string): Promise<AccessView> {
    let p = inFlight.get(who);
    if (!p) {
      p = fetchView().then((view) => {
        known.set(who, view);
        try { storage()?.setItem(PREFIX + who, JSON.stringify(view)); } catch { /* not kept: fine */ }
        for (const l of listeners) l();
        return view;
      }).finally(() => { inFlight.delete(who); });
      inFlight.set(who, p);
    }
    return p;
  }

  const subscribe = (l: () => void) => { listeners.add(l); return () => { listeners.delete(l); }; };
  return { read, load, subscribe };
}
