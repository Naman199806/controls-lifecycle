/**
 * The one demo story (brief 150). One invented plant, Lakeside Bottling, Line 2 (the brief 139 rehearsal plant),
 * one 60-day history, one cast of people and machines. Every demo surface takes its plant, people and numbers from
 * here: Home, Results (the pilot tracker), the case study example, the tour and the use-case pages; the seeded demo
 * database reads the same two files (data/rehearsal/stops.json and story.json) in scripts/seed_demo.py.
 *
 * Numbers are computed, never typed: `IMPACT` comes from the stops by brief 140's rule (./impact.ts) and every
 * surface below words the same `FACTS`. story.test.ts is the consistency test. Everything is labelled "Sample data".
 */
import type { RoiInputs } from "@/features/roi/types";
import { computeImpact, runbookSide, type StoryStop } from "./impact";
import { PLANT_DATA, STORY_DATA } from "./story-data";

export const SAMPLE_LABEL = "Sample data";

export const STOPS: readonly StoryStop[] = PLANT_DATA.stops;
export const PLANT = { name: PLANT_DATA.plant, line: PLANT_DATA.line, label: `${PLANT_DATA.plant}, ${PLANT_DATA.line}` } as const;
export const MACHINES = PLANT_DATA.machines.map((m) => m.name);
export const CAST = STORY_DATA.cast;
export const BASELINE = STORY_DATA.baseline;
export const PILOT = STORY_DATA.pilot;
export const COST_PER_HOUR = PLANT_DATA.cost_per_hour;
export const COST_SOURCE = PLANT_DATA.cost_source;

export type CastKey = (typeof STORY_DATA.cast)[number]["key"];
export function person(k: CastKey): { name: string; role: string } {
  const p = CAST.find((c) => c.key === k);
  if (!p) throw new Error(`no ${k} in the cast`);
  return p;
}

export function stop(wo: string): StoryStop {
  const s = STOPS.find((x) => x.wo === wo);
  if (!s) throw new Error(`no stop ${wo}`);
  return s;
}

/** The headline result, 30 days against 30 days, by brief 140's rule. */
export const IMPACT = computeImpact(STOPS, BASELINE, PILOT, COST_PER_HOUR);
/** The 139 runbook's day-25 hand calculation (what the pilot tracker shows on day 25). */
export const DAY_25 = { start: PILOT.start, end: "2027-01-28" } as const;
export const RUNBOOK = { baseline: runbookSide(STOPS, BASELINE), day25: runbookSide(STOPS, DAY_25) } as const;

// ---- wording: one formatter per kind of number, used by every surface ----------------------------------------

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
export const fmtMin = (m: number) => `${m.toLocaleString("en-US", { maximumFractionDigits: 1 })} min`;
export const fmtUsd = (v: number) => `$${Math.round(v).toLocaleString("en-US")}`;
export function fmtDay(iso: string): string {
  const [y, m, d] = iso.slice(0, 10).split("-").map(Number);
  return `${MONTHS[m - 1]} ${d}, ${y}`;
}
const fmtWindow = (w: { start: string; end: string }) => `${fmtDay(w.start)} to ${fmtDay(w.end)}`;

/** The story's numbers as every page words them. A page that shows one of these shows exactly this text. */
export const FACTS = {
  plant: PLANT.label,
  cost_per_hour: `${fmtUsd(COST_PER_HOUR)} an hour`,
  baseline_window: fmtWindow(BASELINE),
  pilot_window: fmtWindow(PILOT),
  stops_before: String(IMPACT.baseline.stops),
  stops_after: String(IMPACT.pilot.stops),
  mttr_before: fmtMin(IMPACT.baseline.mttr_minutes),
  mttr_after: fmtMin(IMPACT.pilot.mttr_minutes),
  repeat_before: String(IMPACT.baseline.repeat_stops),
  repeat_after: String(IMPACT.pilot.repeat_stops),
  recovered: `${fmtMin(IMPACT.recovered_minutes_per_month)} a month`,
  from_faster_fixes: `${fmtMin(IMPACT.from_faster_fixes)} a month`,
  from_fewer_stops: `${fmtMin(IMPACT.from_fewer_stops)} a month`,
  dollars: `${fmtUsd(IMPACT.dollars_per_month)} a month`,
} as const;
export type FactKey = keyof typeof FACTS;

/** One number on one surface: which fact it is and the text the page shows. */
export interface ShownFact { fact: FactKey; label: string; text: string }
const show = (fact: FactKey, label: string): ShownFact => ({ fact, label, text: FACTS[fact] });

const METHOD = "Racklore impact rule impact-1 (brief 140): MTTR is the mean minutes from stop to running again; a repeat stop is the same fault on the same machine within 14 days; minutes recovered is baseline minus pilot stop minutes per 30 days.";

// ---- the surfaces ----------------------------------------------------------------------------------------------

export interface Surface { name: string; label: typeof SAMPLE_LABEL; title: string; facts: ShownFact[]; text: string[] }

/** Home: the line owner's cockpit for Line 2 with the pilot's result. */
export const HOME: Surface = {
  name: "Home", label: SAMPLE_LABEL, title: `${PLANT.label}: pilot result`,
  facts: [show("mttr_before", "MTTR before"), show("mttr_after", "MTTR in the pilot"), show("repeat_before", "Repeat stops before"),
    show("repeat_after", "Repeat stops in the pilot"), show("recovered", "Downtime recovered"), show("dollars", "Value at the plant's cost")],
  text: [`${PLANT.label}. Downtime recovered: ${FACTS.recovered} (${FACTS.dollars} at ${FACTS.cost_per_hour}).`],
};

/** Results: the pilot tracker after 30 days, baseline against pilot. */
export const RESULTS: Surface = {
  name: "Results", label: SAMPLE_LABEL, title: `${PLANT.label}: 30 days before against 30 days of the pilot`,
  facts: [show("baseline_window", "Baseline"), show("pilot_window", "Pilot"), show("stops_before", "Stops before"),
    show("stops_after", "Stops in the pilot"), show("mttr_before", "MTTR before"), show("mttr_after", "MTTR in the pilot"),
    show("repeat_before", "Repeat stops before"), show("repeat_after", "Repeat stops in the pilot"),
    show("recovered", "Downtime minutes recovered"), show("from_faster_fixes", "of which from faster fixes"),
    show("from_fewer_stops", "of which from fewer stops"), show("dollars", "Value"), show("cost_per_hour", "Plant's cost of downtime")],
  text: [METHOD],
};

/** The case study example: measured results only, each with its window and source. */
export const CASE_STUDY: Surface = {
  name: "Case study example", label: SAMPLE_LABEL, title: `${PLANT.line} at a bottling plant (anonymized): downtime recovered in a 30-day pilot`,
  facts: [show("mttr_before", "MTTR before"), show("mttr_after", "MTTR after"), show("repeat_before", "Repeat stops before"),
    show("repeat_after", "Repeat stops after"), show("recovered", "Downtime minutes recovered"), show("pilot_window", "Pilot")],
  text: [`Measured from the plant's own stops, ${FACTS.baseline_window} against ${FACTS.pilot_window}.`],
};

/** Use case events, by id, with the numbers each walkthrough shows. */
export interface UseCaseNumbers { key: string; label: string; value: string; source: "demo" | { benchmark: string } }

const meanMinutes = (xs: readonly StoryStop[]) => xs.reduce((n, s) => n + s.minutes, 0) / xs.length;
/** Mean minutes of the same fault on the same machine in the 30 days before the pilot. */
export function baselineMean(machine: string, code: string): number {
  const xs = STOPS.filter((s) => s.machine === machine && s.code === code && s.start.slice(0, 10) >= BASELINE.start && s.start.slice(0, 10) <= BASELINE.end);
  if (!xs.length) throw new Error(`no ${machine} ${code} stops before the pilot`);
  return Math.round(meanMinutes(xs) * 10) / 10;
}

export const USE_CASE_EVENTS = STORY_DATA.use_cases;
export type UseCaseId = (typeof STORY_DATA.use_cases)[number]["id"];
export function event(id: string) {
  const e = USE_CASE_EVENTS.find((u) => u.id === id);
  if (!e) throw new Error(`Unknown use case ${id}`);
  return e;
}

export const ENBT_DISCONTINUED = "December 31, 2021";
export const ENBT_REPLACEMENT = "1756-EN2T";
export const CLUTCH_COST = 310;

/** The numbers for one use case, from the stops and the plant's cost. Fixed formulas, no AI. */
export function storyNumbers(id: string, costPerHour: number = COST_PER_HOUR): UseCaseNumbers[] {
  const perMin = costPerHour / 60;
  switch (id) {
    case "night-shift-filler-stop":
    case "new-tech-expert-retired": {
      const e = event(id) as { work_order: string };
      const s = stop(e.work_order);
      const before = baselineMean(s.machine, s.code);
      const saved = Math.round((before - s.minutes) * 10) / 10;
      const head = id === "night-shift-filler-stop"
        ? [{ key: "minutes_with", label: `Fix time with line main's saved fix (${s.wo})`, value: fmtMin(s.minutes), source: "demo" as const }]
        : [{ key: "minutes_with", label: `Fix time from line main's cited answer (${s.wo})`, value: fmtMin(s.minutes), source: "demo" as const },
          { key: "cited_sources", label: "Sources cited in the answer", value: String((event(id) as { cited: readonly string[] }).cited.length), source: "demo" as const }];
      return [
        ...head,
        { key: "minutes_before", label: `${s.machine} ${s.code} before the pilot (mean)`, value: fmtMin(before), source: "demo" },
        { key: "minutes_saved", label: "Minutes saved", value: fmtMin(saved), source: "demo" },
        { key: "dollars_saved", label: `Downtime cost avoided at ${fmtUsd(costPerHour)}/h`, value: fmtUsd(saved * perMin), source: "demo" },
      ];
    }
    case "discontinued-ethernet-bridge": {
      const e = event(id) as { exposure_hours: number };
      return [
        { key: "discontinued_on", label: "1756-ENBT discontinued", value: ENBT_DISCONTINUED, source: { benchmark: "rockwell-1756-enbt" } },
        { key: "replacement", label: "Functional replacement to check", value: ENBT_REPLACEMENT, source: { benchmark: "rockwell-1756-enbt" } },
        { key: "on_shelf", label: "Spares on the shelf", value: "0", source: "demo" },
        { key: "exposure_dollars", label: `Exposure if it fails with no spare (${e.exposure_hours} h)`, value: fmtUsd(e.exposure_hours * costPerHour), source: "demo" },
      ];
    }
    case "unapproved-plc-change":
      return [
        { key: "unapproved_changes", label: "Rung changes with no approved change request", value: "1", source: "demo" },
        { key: "requests_filed_after", label: "Change requests filed after the fact", value: "1", source: "demo" },
      ];
    case "retrofit-proves-itself": {
      const e = event(id) as { before: readonly string[]; after: readonly string[] };
      const before = e.before.map(stop);
      const minutes = before.reduce((n, s) => n + s.minutes, 0);
      return [
        { key: "head4_before", label: "Head 4 torque faults in the 30 days before", value: `${before.length} stops, ${fmtMin(minutes)}`, source: "demo" },
        { key: "head4_after", label: "Head 4 torque faults in the pilot after the swap", value: `${e.after.length} stops`, source: "demo" },
        { key: "downtime_cost_before", label: `Their downtime cost at ${fmtUsd(costPerHour)}/h`, value: fmtUsd(minutes * perMin), source: "demo" },
        { key: "part_cost", label: "Part: clutch assembly CP-CLUTCH-H4", value: fmtUsd(CLUTCH_COST), source: "demo" },
      ];
    }
    default:
      throw new Error(`Unknown use case ${id}`);
  }
}

/** Tour: the plain-words bodies of the steps that quote the story. */
export const TOUR: Surface = {
  name: "Tour", label: SAMPLE_LABEL, title: "Show me Racklore",
  facts: [show("plant", "Plant"), show("recovered", "Downtime recovered"), show("mttr_before", "MTTR before"), show("mttr_after", "MTTR in the pilot")],
  text: [
    `Home opens on ${PLANT.label}: in its 30-day pilot MTTR went from ${FACTS.mttr_before} to ${FACTS.mttr_after} and repeat stops from ${FACTS.repeat_before} to ${FACTS.repeat_after}, ${FACTS.recovered} recovered.`,
    `${fmtDay(event("night-shift-filler-stop").date)}, end of the night shift: the filler stops on F201 and the tech follows line main's saved fix. Running again in ${fmtMin(stop("WO-24209").minutes)}.`,
  ],
};

/** The ROI calculator's example: the sample plant's own baseline (the Racklore effects stay assumptions). */
export function roiExample(base: RoiInputs): RoiInputs {
  return {
    ...base, industry: "custom", cost_per_hour: COST_PER_HOUR, lines: 1,
    stops_per_month: IMPACT.baseline.stops, minutes_to_fix: IMPACT.baseline.mttr_minutes,
    repeat_share_pct: Math.round((IMPACT.baseline.repeat_stops / IMPACT.baseline.stops) * 1000) / 10,
  };
}

/** Every surface the consistency test reads. Use-case pages are checked through `storyNumbers`. */
export const SURFACES: readonly Surface[] = [HOME, RESULTS, CASE_STUDY, TOUR];
