/** What each KPI number looked like where it was shown, kept for the tab's lifetime so a number can say "another page
 *  shows a different value, and here is why". Held in memory only; nothing is stored or sent. */
import type { Reading } from "./explain";

const seen = new Map<string, Reading>();

export function noteReading(r: Reading): void {
  seen.set(`${r.kpi}|${r.ownerId}|${r.period}|${r.scope ?? ""}|${r.page ?? ""}`, r);
}

export const readingsFor = (kpi: string, ownerId: string): Reading[] => [...seen.values()].filter((r) => r.kpi === kpi && r.ownerId === ownerId);
