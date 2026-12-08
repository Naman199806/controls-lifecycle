/**
 * One availability call per screen: every PartAvailability that mounts in the same tick joins one batch
 * (per plant), and answers are cached for the page so moving between tabs does not refetch. Pure (the
 * fetch is injected): unit-tested in batcher.test.ts.
 */
import { catalogKey } from "./logic";
import type { PartAvailabilityItem, PartAvailabilityResponse } from "./types";

export type FetchBatch = (catalogNumbers: string[], plantId: string | null) => Promise<PartAvailabilityResponse>;

interface Pending { catalog: string; resolve: (v: PartAvailabilityItem) => void; reject: (e: unknown) => void }

/** The API's per-request limit. */
export const MAX_BATCH = 200;

export function createAvailabilityLoader(fetchBatch: FetchBatch, opts: { ttlMs?: number; now?: () => number; schedule?: (fn: () => void) => void } = {}) {
  const ttl = opts.ttlMs ?? 60_000;
  const now = opts.now ?? Date.now;
  const schedule = opts.schedule ?? ((fn: () => void) => { setTimeout(fn, 0); });
  const cache = new Map<string, { at: number; value: Promise<PartAvailabilityItem> }>();
  const queues = new Map<string, Pending[]>();
  let calls = 0;

  const cacheKey = (plantId: string | null, catalog: string) => `${plantId ?? ""}|${catalogKey(catalog)}`;

  async function flush(plantKey: string) {
    const queue = queues.get(plantKey) ?? [];
    queues.delete(plantKey);
    const plantId = plantKey || null;
    for (let i = 0; i < queue.length; i += MAX_BATCH) {
      const chunk = queue.slice(i, i + MAX_BATCH);
      const unique = [...new Map(chunk.map((p) => [catalogKey(p.catalog), p.catalog])).values()];
      calls += 1;
      try {
        const res = await fetchBatch(unique, plantId);
        const byKey = new Map(res.items.map((it) => [catalogKey(it.catalog_number), it]));
        for (const p of chunk) {
          const it = byKey.get(catalogKey(p.catalog));
          if (it) p.resolve(it); else p.reject(new Error(`No availability for ${p.catalog}`));
        }
      } catch (e) {
        for (const p of chunk) { cache.delete(cacheKey(plantId, p.catalog)); p.reject(e); }
      }
    }
  }

  function load(catalog: string, plantId: string | null): Promise<PartAvailabilityItem> {
    const key = cacheKey(plantId, catalog);
    const hit = cache.get(key);
    if (hit && now() - hit.at < ttl) return hit.value;
    const value = new Promise<PartAvailabilityItem>((resolve, reject) => {
      const plantKey = plantId ?? "";
      const q = queues.get(plantKey);
      if (q) q.push({ catalog, resolve, reject });
      else { queues.set(plantKey, [{ catalog, resolve, reject }]); schedule(() => { void flush(plantKey); }); }
    });
    cache.set(key, { at: now(), value });
    return value;
  }

  return {
    load,
    /** Drop cached answers (after a storeroom import, for example). */
    clear: () => cache.clear(),
    /** How many batch calls were made (tests and the browser spec read this). */
    get calls() { return calls; },
  };
}
