/**
 * Brief 260: look ahead. Hovering or focusing a link or a list row starts the read the next screen will make, so by the
 * click the answer is already here. The answer is handed to the first matching `api.get` once (within TTL) and then
 * forgotten, so a screen never shows data older than a few seconds that it did not ask for.
 *
 * No imports from ./client (the client imports this), so `warm` takes the loader. Reads only: nothing here writes.
 */
export const WARM_TTL_MS = 15_000;
const MAX_WARM = 40;

interface Entry { at: number; promise: Promise<unknown> }
const warmed = new Map<string, Entry>();

export function warmKey(path: string, query?: Record<string, string | number | boolean | undefined>): string {
  const qs = Object.entries(query ?? {}).filter(([, v]) => v !== undefined).map(([k, v]) => `${k}=${String(v)}`).sort().join("&");
  return qs ? `${path}?${qs}` : path;
}

/** Start `load` unless this read is already warm (or in flight). A failed warm-up is forgotten, never shown. */
export function warm(key: string, load: () => Promise<unknown>, now: number = Date.now()): void {
  const have = warmed.get(key);
  if (have && now - have.at < WARM_TTL_MS) return;
  if (warmed.size >= MAX_WARM) warmed.delete(warmed.keys().next().value as string);
  const promise = load();
  warmed.set(key, { at: now, promise });
  promise.catch(() => { if (warmed.get(key)?.promise === promise) warmed.delete(key); });
}

/** The warm answer for this read, once, if it is fresh. */
export function takeWarm<T>(key: string, now: number = Date.now()): Promise<T> | undefined {
  const e = warmed.get(key);
  if (!e) return undefined;
  warmed.delete(key);
  return now - e.at < WARM_TTL_MS ? (e.promise as Promise<T>) : undefined;
}

export function clearWarm(): void { warmed.clear(); }
