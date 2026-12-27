/** Offline sample of the plant map (brief 316): invented outlines for the sample plants. Labelled as sample data. */
import { sampleLayout } from "../line-map/mock";
import { samplePortfolio } from "../portfolio/mock";
import type { LineStateRow, PlanPreview, Place, PlantMap } from "./types";

type Named = { id: string; name: string };
export type SampleWorld = { plantId: string; plants: Named[]; lines: Named[]; machines: Named[] };

const W = 80000, D = 40000;
const box = (x: number, y: number, w: number, h: number) => [[x, y], [x + w, y], [x + w, y + h], [x, y + h]];
const SLOTS = [box(5000, 6000, 32000, 9000), box(43000, 6000, 32000, 9000), box(5000, 24000, 30000, 11000), box(43000, 24000, 30000, 11000)];
const WALLS = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${W} ${D}" fill="none" stroke="currentColor">`
  + `<path vector-effect="non-scaling-stroke" d="M0 0H${W}V${D}H0Z M0 20000H${W}"/></svg>`;
const STATES = ["running", "stopped", "faulted", "unknown"];

/** Plants a person has placed lines on during this visit (nothing is kept after a reload). */
const saved = new Map<string, Place[]>();

function placesOf(w: SampleWorld): Place[] | null {
  const mine = saved.get(w.plantId);
  if (mine) return mine;
  // the first sample plant comes with a plan; its fourth line is left off it, so that case shows too
  return w.plantId === "plant-akron" ? w.lines.slice(0, 3).map((l, i) => ({ line_id: l.id, footprint: SLOTS[i] })) : null;
}

export function sampleMap(w: SampleWorld): PlantMap {
  const places = placesOf(w);
  const facts = new Map(samplePortfolio().lines.map((l) => [l.line_id, l]));
  return {
    plant_id: w.plantId, plant_name: w.plants.find((p) => p.id === w.plantId)?.name ?? "Plant", plants: w.plants,
    week: "2026-W50", can_edit: true,
    state_rule: "A line shows its worst machine: faulted, then stopped, then running, then idle. No machine reporting: no data.",
    oee_source: "OEE bands: 85 % world class (Nakajima, Introduction to TPM, 1988); under 60 % low (Vorne, oee.com).",
    plan: places ? { width_mm: W, depth_mm: D, background_svg: WALLS, source_name: "sample_plant_floor_plan.dxf", updated_at: "2026-12-14T08:00:00Z" } : null,
    lines: w.lines.map((l, i) => {
      const f = facts.get(l.id);
      const oee = f?.oee ?? null;
      const layout = i === 0 && w.machines.length ? sampleLayout(w.machines) : null;
      return {
        line_id: l.id, name: l.name, sample: true,
        footprint: places?.find((p) => p.line_id === l.id)?.footprint ?? null,
        drawing: layout ? { width_mm: layout.width_mm, depth_mm: layout.depth_mm,
          shapes: layout.items.filter((x) => x.kind === "machine" || x.kind === "conveyor").map((x) => ({ kind: x.kind, footprint: x.footprint })) } : null,
        oee, oee_band: oee == null ? "none" : oee >= 0.85 ? "high" : oee < 0.6 ? "low" : "middle",
        marks: f ? f.marks.map((m) => m.reason) : ["No data for the week"],
      };
    }),
  };
}

export const sampleStates = (lines: ReadonlyArray<Named>): LineStateRow[] =>
  lines.map((l, i) => ({ line_id: l.id, state: STATES[i % STATES.length], machines: 3, reporting: STATES[i % STATES.length] === "unknown" ? 0 : 3 }));

export function samplePreview(w: SampleWorld): PlanPreview {
  return {
    width_mm: W, depth_mm: D, background_svg: WALLS, units: "mm", units_source: "drawing",
    outlines: w.lines.slice(0, SLOTS.length).map((l, i) => ({
      key: `item-${i + 1}`, name: l.name, footprint: SLOTS[i], line_id: l.id, match: "exact", score: 1,
    })),
    lines_unmatched: w.lines.slice(SLOTS.length).map((l) => l.name),
    warnings: ["Sample data: the offline build does not read your file."],
  };
}

export const sampleSave = (plantId: string, places: Place[]) => { saved.set(plantId, places); };

/** Offline only, ?sample=600: a made-up plant of lines of 60 machines, for the speed and memory checks (brief 342). */
export function bigSampleMap(machines: number): PlantMap {
  const count = Math.max(1, Math.min(20, Math.round(machines / 60)));
  const layout = sampleLayout(Array.from({ length: 60 }, (_, i) => ({ id: `sample-${i + 1}`, name: `Sample machine ${i + 1}` })));
  const w = layout.width_mm, d = layout.depth_mm, gap = 6000;
  const shapes = layout.items.filter((x) => x.kind === "machine" || x.kind === "conveyor").map((x) => ({ kind: x.kind, footprint: x.footprint }));
  return {
    plant_id: "sample-plant", plant_name: "Sample plant", plants: [{ id: "sample-plant", name: "Sample plant" }], week: null, can_edit: false,
    state_rule: "A line shows its worst machine: faulted, then stopped, then running, then idle. No machine reporting: no data.",
    oee_source: "Sample data.",
    plan: {
      width_mm: 2 * w + 3 * gap, depth_mm: Math.ceil(count / 2) * (d + gap) + gap, background_svg: "", source_name: "sample",
      updated_at: "2026-12-14T08:00:00Z",
    },
    lines: Array.from({ length: count }, (_, i) => ({
      line_id: `sample-line-${i + 1}`, name: `Sample line ${i + 1}`, sample: true,
      footprint: box(gap + (i % 2) * (w + gap), gap + Math.floor(i / 2) * (d + gap), w, d),
      drawing: { width_mm: w, depth_mm: d, shapes }, oee: null, oee_band: "none", marks: [],
    })),
  };
}
