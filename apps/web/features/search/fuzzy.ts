/**
 * Typo tolerance and shop vocabulary for search (brief 263). Pure, so they are unit-tested without a browser.
 *
 * - `editDistance`: Damerau-Levenshtein (a swapped pair of letters costs 1), stopped early once it passes `max`.
 * - `allowedEdits`: how many slips a word of that length may have. Short words get none ("pm" must not find "pd").
 * - `expandTerms`: abbreviations and synonyms a word stands for ("VFD" and "drive", "E-stop" and "estop").
 */
export const compactOf = (s: string): string => s.toLowerCase().replace(/[^a-z0-9]/g, "");

/** Edits allowed for a word of `len` letters: none under 4, one up to 7, two from 8. */
export function allowedEdits(len: number): number {
  return len < 4 ? 0 : len < 8 ? 1 : 2;
}

/** Optimal-string-alignment distance between `a` and `b`, or `max + 1` as soon as it is certain to exceed `max`. */
export function editDistance(a: string, b: string, max: number): number {
  if (a === b) return 0;
  if (Math.abs(a.length - b.length) > max) return max + 1;
  let prev2: number[] = [];
  let prev = Array.from({ length: b.length + 1 }, (_, j) => j);
  for (let i = 1; i <= a.length; i++) {
    const cur = [i];
    let rowMin = i;
    for (let j = 1; j <= b.length; j++) {
      const cost = a[i - 1] === b[j - 1] ? 0 : 1;
      let d = Math.min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + cost);
      if (i > 1 && j > 1 && a[i - 1] === b[j - 2] && a[i - 2] === b[j - 1]) d = Math.min(d, prev2[j - 2] + 1);
      cur[j] = d;
      if (d < rowMin) rowMin = d;
    }
    if (rowMin > max) return max + 1;
    prev2 = prev;
    prev = cur;
  }
  return prev[b.length];
}

/** True when `word` is a slip of `target`, or of the start of `target` (the person has not finished typing). */
export function isNear(word: string, target: string): boolean {
  const w = compactOf(word);
  const t = compactOf(target);
  const max = allowedEdits(w.length);
  if (!max || !t) return false;
  if (editDistance(w, t, max) <= max) return true;
  return t.length > w.length && editDistance(w, t.slice(0, w.length), max) <= max;
}

/** Groups of words that mean the same thing on a plant floor. Compact form: lower case, letters and digits only. */
const GROUPS: string[][] = [
  ["vfd", "drive", "drives", "inverter", "acdrive", "powerflex"],
  ["estop", "emergencystop"],
  ["plc", "controller", "processor"],
  ["hmi", "panelview", "operatorpanel", "touchscreen"],
  ["pm", "preventive", "preventivemaintenance"],
  ["loto", "lockout", "tagout", "lockouttagout"],
  ["sop", "procedure", "workinstruction"],
  ["wo", "workorder", "ticket"],
  ["ethernet", "enet", "network"],
  ["psu", "powersupply"],
  ["prox", "proximity", "proxsensor"],
  ["pe", "photoeye", "photoelectric"],
  ["motor", "mtr"],
  ["conveyor", "conv"],
  ["fault", "alarm", "error"],
];

/** Two-word spellings folded to one word before matching, so "e stop" and "emergency stop" reach "estop". */
const PHRASES: [RegExp, string][] = [
  [/\be[\s-]+stop\b/g, "estop"],
  [/\bemergency[\s-]+stop\b/g, "estop"],
  [/\bphoto[\s-]+eye\b/g, "photoeye"],
  [/\bpower[\s-]+supply\b/g, "psu"],
  [/\bwork[\s-]+order\b/g, "wo"],
];

export function foldPhrases(query: string): string {
  let q = query.toLowerCase();
  for (const [re, to] of PHRASES) q = q.replace(re, to);
  return q;
}

/** The other words a (compact) word stands for. Empty when it has no synonym. */
export function synonymsOf(word: string): string[] {
  const c = compactOf(word);
  if (!c) return [];
  const out = new Set<string>();
  for (const g of GROUPS) if (g.includes(c)) for (const x of g) if (x !== c) out.add(x);
  return [...out];
}
