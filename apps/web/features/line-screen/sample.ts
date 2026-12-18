import type { ScreenData } from "./logic";

/** Synthetic sample for the demo build and the screenshots. Times are relative to `now` so the timer always runs. */
export function sampleScreen(lineId: string, now: Date): ScreenData {
  const ago = (min: number) => new Date(now.getTime() - min * 60_000).toISOString();
  return {
    sample: true,
    line: {
      line_id: lineId, line_name: "Line 4 · Body in white", plant_name: "Plant 2", fetched_at: now.toISOString(),
      machines: [
        { id: "m4", name: "Robot 4", open_faults: 1, top_title: "J2 pulse coder disconnected", top_code: "SRVO-068", top_severity: 1, top_started_at: ago(14) },
        { id: "m3", name: "Robot 3", open_faults: 0, top_title: null, top_code: null, top_severity: null, top_started_at: null },
        { id: "m9", name: "Weld controller 9", open_faults: 0, top_title: null, top_code: null, top_severity: null, top_started_at: null },
      ],
    },
    shift: { output: 312, plan: 400, next_changeover: { at: new Date(now.getTime() + 95 * 60_000).toISOString(), from_product: "Door A", to_product: "Door B" } },
  };
}
