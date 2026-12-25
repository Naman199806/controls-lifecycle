/** The Spanish words, once they have arrived (brief 348). English is bundled; Spanish is one file (app/(files)/i18n/es.json),
 *  fetched only for a Spanish reader. The object is filled in place, so every catalog that holds it sees the words. */
export const ES_URL = "/i18n/es.json";
export const es: Record<string, string> = {};

type Words = Record<string, string>;
/** What the inline head script (./early) leaves on the window. */
type Early = Window & { __rlEs?: Promise<Words | null>; __rlEsWords?: Words };

let ready = false;
let pending: Promise<void> | null = null;

export const spanishReady = () => ready;

export function addSpanish(words: Words): void {
  Object.assign(es, words);
  ready = true;
}

async function fetchWords(): Promise<Words> {
  const w = window as Early;
  const early = w.__rlEsWords ?? (await w.__rlEs);
  w.__rlEs = undefined;                       // a failed early request is not asked twice
  if (early) return early;
  const res = await fetch(ES_URL);
  if (!res.ok) throw new Error(`${ES_URL}: ${res.status}`);
  return (await res.json()) as Words;
}

/** One request at a time, none once the words are here; a failed one can be tried again. */
export function loadSpanish(get: () => Promise<Words> = fetchWords): Promise<void> {
  if (ready) return Promise.resolve();
  pending ??= get().then(addSpanish).finally(() => { pending = null; });
  return pending;
}
