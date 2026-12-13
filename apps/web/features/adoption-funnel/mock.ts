/** Synthetic sample events for the offline demo (no API). Opaque account ids, no names, no emails. */
import { STEPS, type FunnelEvent } from "./types";

const PEOPLE: { role: string; plant: string; line: string; reached: number; start: number }[] = [
  { role: "maintenance", plant: "Northfield", line: "Line 1", reached: 6, start: 26 },
  { role: "maintenance", plant: "Northfield", line: "Line 1", reached: 5, start: 25 },
  { role: "maintenance", plant: "Northfield", line: "Line 2", reached: 4, start: 22 },
  { role: "maintenance", plant: "Northfield", line: "Line 2", reached: 2, start: 21 },
  { role: "operator", plant: "Northfield", line: "Line 1", reached: 4, start: 20 },
  { role: "operator", plant: "Northfield", line: "Line 1", reached: 2, start: 20 },
  { role: "operator", plant: "Northfield", line: "Line 2", reached: 1, start: 18 },
  { role: "operator", plant: "Northfield", line: "Line 2", reached: 0, start: 17 },
  { role: "engineer", plant: "Northfield", line: "Line 3", reached: 6, start: 28 },
  { role: "engineer", plant: "Southgate", line: "Line 7", reached: 3, start: 15 },
  { role: "engineer", plant: "Southgate", line: "Line 7", reached: 1, start: 14 },
  { role: "maintenance", plant: "Southgate", line: "Line 7", reached: 5, start: 12 },
  { role: "maintenance", plant: "Southgate", line: "Line 8", reached: 3, start: 11 },
  { role: "maintenance", plant: "Southgate", line: "Line 8", reached: 0, start: 9 },
  { role: "operator", plant: "Southgate", line: "Line 8", reached: 2, start: 8 },
  { role: "owner", plant: "Southgate", line: "Line 7", reached: 6, start: 13 },
];

/** `reached` = how many steps the account has done (0 = only invited). */
export function sampleEvents(now: Date): FunnelEvent[] {
  const out: FunnelEvent[] = [];
  PEOPLE.forEach((p, n) => {
    const account = `acct-${String(n + 1).padStart(2, "0")}`;
    for (let i = 0; i <= Math.min(p.reached, STEPS.length - 1); i++) {
      if (i > p.reached) break;
      const daysAgo = Math.max(0, p.start - i * 2);
      out.push({ step: STEPS[i].key, tenant: "sample", account, role: p.role, plant: p.plant, line: p.line, at: new Date(now.getTime() - daysAgo * 86_400_000).toISOString() });
    }
  });
  return out;
}
