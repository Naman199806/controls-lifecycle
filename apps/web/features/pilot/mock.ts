/** Synthetic sample for the pilot proof page (brief 278). Invented numbers and invented line names: no real plant, person
 *  or company. The page labels it "Sample data". */
import type { LineIn, ScorecardIn, StopIn } from "./types";

const DAY = 86_400_000;
const addDays = (d: string, n: number) => new Date(Date.parse(`${d}T00:00:00Z`) + n * DAY).toISOString().slice(0, 10);

function gen(first: string, n: number, minutes: number, everyHours = 48): StopIn[] {
  const t0 = Date.parse(`${first}T08:00:00Z`);
  return Array.from({ length: n }, (_, i) => {
    const s = t0 + i * everyHours * 3_600_000;
    return { start: new Date(s).toISOString(), end: new Date(s + minutes * 60_000).toISOString(), machine: "M1", fault_code: `F${i % 3}`, ref: `s${i}` };
  });
}
const pilotWeeks = (goLive: string, weeks: number, perWeek: number, minutes: number) =>
  Array.from({ length: weeks }, (_, w) => gen(addDays(goLive, 7 * w), perWeek, minutes)).flat();

export const SAMPLE_GO_LIVE = "2027-02-01";
export const SAMPLE_AS_OF = "2027-03-14";

const volume = (go: string, high: [number, number]): Record<string, number> =>
  Object.fromEntries(Array.from({ length: 42 }, (_, d) => [addDays(go, d), d >= high[0] && d < high[1] ? 150 : 100]));

const filler: LineIn = { line_id: "line-filler-2", name: "Filler 2", stops: [...gen("2027-01-04", 14, 30), ...pilotWeeks(SAMPLE_GO_LIVE, 6, 3, 20)] };
const capper: LineIn = {
  line_id: "line-capper-1", name: "Capper 1", stops: [...gen("2027-01-04", 16, 24), ...pilotWeeks(SAMPLE_GO_LIVE, 6, 3, 18)],
  baseline_volume: 2800, volume_by_day: volume(SAMPLE_GO_LIVE, [7, 14]), other_down: [["2027-02-17", "planned shutdown"], ["2027-02-18", "planned shutdown"]],
};
const labeler: LineIn = { line_id: "line-labeler-3", name: "Labeler 3", stops: [...gen("2027-01-04", 5, 15), ...pilotWeeks(SAMPLE_GO_LIVE, 6, 2, 10)] };

export const SAMPLE_INPUT: ScorecardIn = {
  baseline: ["2027-01-04", "2027-01-31"], go_live: SAMPLE_GO_LIVE, as_of: SAMPLE_AS_OF,
  locked_at: "2027-01-31T08:00:00Z", locked_by: "Sample controls engineer", lines: [filler, capper, labeler],
};

export const SAMPLE_PLANT = "Sample Plant";
