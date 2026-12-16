/** Reading numbers the way pages print them, so one value can be compared across pages (brief 144). */

/** "3 h 15 min" → 195, "195 min" → 195, "2 h" → 120. The first duration in the text; NaN when there is none. */
export function minutesIn(text: string): number {
  const m = /(?:(\d+)\s*h)?\s*(?:(\d+)\s*min)?/g;
  for (const hit of text.replace(/(\d),(?=\d{3})/g, "$1").matchAll(m)) {
    if (!hit[1] && !hit[2]) continue;
    return Number(hit[1] ?? 0) * 60 + Number(hit[2] ?? 0);
  }
  return Number.NaN;
}

