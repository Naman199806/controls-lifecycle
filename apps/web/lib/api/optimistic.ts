/**
 * Brief 260: a write shows at once, goes to the server in the background, and is put back (with the reason, inline)
 * if the server refuses. One helper so every screen does it the same way. Read-only toward plant systems: this only
 * wraps Racklore's own API calls.
 *
 *   const r = await optimistic({
 *     apply: () => setStatus("done"),        // what the person sees now
 *     rollback: () => setStatus(before),     // put back exactly what apply changed
 *     commit: () => api.post(...),           // the real call
 *   });
 *   if (!r.ok) setError(r.error);            // already rolled back; say why next to the control
 */
import { ApiError } from "./client";

export type Outcome<R> = { ok: true; value: R } | { ok: false; error: string; cause: unknown };

export interface OptimisticOptions<R> {
  apply: () => void;
  rollback: () => void;
  commit: () => Promise<R>;
  /** The server's answer, to replace what apply guessed (ids, timestamps). Not called after a rollback. */
  reconcile?: (value: R) => void;
}

/** Words for a person: the server's own message when it sent one. */
export function errorMessage(e: unknown): string {
  if (e instanceof ApiError) return e.message || "The server did not accept that.";
  if (e instanceof Error && e.message) return e.message;
  return "That did not work. Nothing was changed.";
}

export async function optimistic<R>(o: OptimisticOptions<R>): Promise<Outcome<R>> {
  o.apply();
  try {
    const value = await o.commit();
    o.reconcile?.(value);
    return { ok: true, value };
  } catch (cause) {
    o.rollback();
    return { ok: false, error: errorMessage(cause), cause };
  }
}

/**
 * Per-key undo for changes that overlap: two quick edits to one thing, the first fails. Rolling the first back must not
 * wipe the second. `begin(key)` returns a token; `isLatest(token)` says whether a newer change to the same key started.
 */
export function changeLog() {
  const latest = new Map<string, number>();
  let n = 0;
  return {
    begin(key: string): { key: string; n: number } { const t = { key, n: ++n }; latest.set(key, t.n); return t; },
    isLatest(t: { key: string; n: number }): boolean { return latest.get(t.key) === t.n; },
    done(t: { key: string; n: number }) { if (latest.get(t.key) === t.n) latest.delete(t.key); },
  };
}
