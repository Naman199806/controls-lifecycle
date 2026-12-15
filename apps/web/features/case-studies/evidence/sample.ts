/** Synthetic evidence for the offline demo and tests: no customer data. Deterministic (no randomness, no clock). */
import type { EvidenceSource, ShiftRecord, ShiftTrust } from "./types";

const DAY = 86_400_000;
const iso = (ms: number) => new Date(ms).toISOString().slice(0, 10);

function shifts(o: { from: string; days: number; doneAt: string; before: number; after: number; trust?: (i: number, after: boolean) => ShiftTrust; prefix: string }): ShiftRecord[] {
  const out: ShiftRecord[] = [];
  const start = Date.UTC(+o.from.slice(0, 4), +o.from.slice(5, 7) - 1, +o.from.slice(8, 10));
  let i = 0;
  for (let d = 0; d < o.days; d++) {
    const ms = start + d * DAY;
    const dow = new Date(ms).getUTCDay();
    if (dow === 0 || dow === 6) continue;
    const date = iso(ms);
    const after = date >= o.doneAt;
    for (const pattern of ["Day 06:00-14:00", "Night 22:00-06:00"]) {
      i++;
      const bad = pattern.startsWith("Night") ? 0 : 3;
      out.push({
        id: `${o.prefix}-${i}`, date, pattern, product: Math.floor(d / 7) % 2 === 0 ? "Cola 330 ml" : "Lemon 330 ml",
        trust: o.trust ? o.trust(i, after) : i % 13 === 0 ? "check" : "trusted",
        reason_coverage_pct: 55 + ((i * 7) % 36), downtime_minutes: (after ? o.after : o.before) + ((i * 7) % 13) - bad, stops: after ? 2 + (i % 3) : 5 + (i % 4),
        oee_pct: (after ? 72 : 66) + (i % 4),
      });
    }
  }
  return out;
}

const PLANT = "Harbor Beverage Co. (sample)";

export function sampleSources(): EvidenceSource[] {
  return [
    {
      kind: "fix", id: "sample-fix-f21", title: "Re-aim the infeed sensor on Filler 2 (fault F21 jam)", plant_name: PLANT, line_name: "Line A1", machine_name: "Filler 2",
      done_at: "2026-10-26", cost_per_minute: 14, tickets: [{ id: "T-118", title: "F21 jams at infeed" }, { id: "T-121", title: "Order guide rail" }],
      line_book_changes: [{ id: "LB-9", title: "Infeed guide rail position" }],
      shifts: shifts({ from: "2026-08-31", days: 105, doneAt: "2026-10-26", before: 62, after: 28, prefix: "a1" }),
    },
    {
      kind: "project", id: "sample-project-changeover", title: "Changeover retrofit on Line A1", plant_name: PLANT, line_name: "Line A1", machine_name: null,
      done_at: "2026-12-08", cost_per_minute: null, tickets: [{ id: "T-140", title: "Quick-change tooling" }], line_book_changes: [],
      shifts: shifts({ from: "2026-11-16", days: 29, doneAt: "2026-12-08", before: 55, after: 40, prefix: "p1", trust: (i, after) => (after && i % 3 !== 0 ? "check" : "trusted") }),
    },
    {
      kind: "fix", id: "sample-fix-encoder", title: "Replace the encoder cable on Labeller 1", plant_name: PLANT, line_name: "Line A1", machine_name: "Labeller 1",
      done_at: "2026-11-23", cost_per_minute: null, tickets: [], line_book_changes: [],
      shifts: shifts({ from: "2026-10-26", days: 50, doneAt: "2026-11-23", before: 30, after: 20, prefix: "e1", trust: (_i, after) => (after ? "trusted" : "not_enough_data") }),
    },
  ];
}
