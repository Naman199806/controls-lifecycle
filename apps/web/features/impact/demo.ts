/** Offline demo (brief 140): a synthetic stop log for "Filler line 1", run through the tested mirror of
 *  `rules.impact`, so the demo shows the same kind of number, checks and arithmetic the API returns.
 *  Pilot started 2026-11-02: baseline 3 Oct to 1 Nov, pilot 2 Nov to 1 Dec. Synthetic data only. */
import { computeImpact, type ImpactStopIn } from "./logic";
import type { ImpactResult } from "./types";

const MACHINES = ["Filler", "Capper", "Labeller", "Case packer"];
const FAULTS = ["JAM-INFEED", "COMMLOSS", "LOW-AIR", "LABEL-SKEW"];

function stops(first: string, n: number, every_hours: number, minutes: number[], repeatEvery: number, missingAt = -1): ImpactStopIn[] {
  const t0 = Date.parse(`${first}T05:30:00Z`);
  return Array.from({ length: n }, (_, i) => {
    const start = t0 + i * every_hours * 3_600_000;
    const repeat = repeatEvery > 0 && i % repeatEvery === 1;
    return {
      start: new Date(start).toISOString(),
      end: i === missingAt ? null : new Date(start + minutes[i % minutes.length] * 60_000).toISOString(),
      machine: MACHINES[repeat ? 0 : i % MACHINES.length], fault_code: FAULTS[repeat ? 1 : (i * 3) % FAULTS.length],
      ref: `stop-log row ${i + 1}`,
    };
  });
}

/** A done project (marked done 2026-11-09): 28 days before against 28 days after, the capper's stop log. */
export const DEMO_PROJECT_IMPACT: ImpactResult = computeImpact({
  baseline: ["2026-10-12", "2026-11-08"], pilot: ["2026-11-09", "2026-12-06"],
  stops: [
    ...stops("2026-10-12", 14, 46, [34, 41, 28, 39], 4),
    ...stops("2026-11-09", 11, 58, [26, 31, 22], 0),
  ],
});

/** The stop log behind DEMO_IMPACT (Results lists these as the stops behind each number). */
export const DEMO_IMPACT_STOPS: ImpactStopIn[] = [
  ...stops("2026-10-03", 16, 43, [52, 38, 61, 44, 47], 3, 9),
  ...stops("2026-11-02", 12, 57, [36, 29, 41, 33], 6),
];

export const DEMO_IMPACT: ImpactResult = computeImpact({
  baseline: ["2026-10-03", "2026-11-01"], pilot: ["2026-11-02", "2026-12-01"],
  stops: DEMO_IMPACT_STOPS,
  baseline_volume: 1_840_000, pilot_volume: 1_610_000,
});
