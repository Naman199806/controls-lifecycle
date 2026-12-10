/**
 * The demo story's consistency test (brief 150): one plant, one history, the same numbers on every page.
 * Loads the mock data and checks that Home, Results, the case study example, the tour, the use-case pages, the ROI
 * example and the offline mock plant all show the numbers computed from the one list of stops.
 */
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { calculateRoi, DEFAULT_INPUTS } from "../../features/roi/logic";
import { numbersFor, USE_CASES, DEMO_LABEL } from "../../features/use-cases/logic";
import { MOCK_ITEMS, MOCK_RESULT } from "../mock";
import { computeImpact, repeatStops, roundHalf } from "./impact";
import {
  BASELINE, CASE_STUDY, CAST, COST_PER_HOUR, FACTS, HOME, IMPACT, PILOT, PLANT, RESULTS, RUNBOOK, SAMPLE_LABEL, STOPS,
  SURFACES, TOUR, USE_CASE_EVENTS, baselineMean, event, roiExample, stop, storyNumbers,
} from "./story";
import { PLANT_DATA, STORY_DATA } from "./story-data";

const DATA = new URL("../../../../data/rehearsal/", import.meta.url);
const read = (rel: string) => readFileSync(fileURLToPath(new URL(rel, DATA)), "utf8");
const json = (rel: string) => { const { _about, ...rest } = JSON.parse(read(rel)); void _about; return rest; };
const value = (id: string, key: string) => {
  const n = numbersFor(id).find((x) => x.key === key);
  assert.ok(n, `${id}.${key}`);
  return n.value;
};

test("story-data.ts mirrors data/rehearsal/stops.json and story.json field for field", () => {
  assert.deepEqual(JSON.parse(JSON.stringify(PLANT_DATA)), json("stops.json"));
  assert.deepEqual(JSON.parse(JSON.stringify(STORY_DATA)), json("story.json"));
});

test("one plant, one 60-day history: 30 days before day 1, 30 days of pilot", () => {
  assert.equal(PLANT.label, "Lakeside Bottling, Line 2");
  assert.equal(PILOT.start, PLANT_DATA.day1);
  assert.equal(BASELINE.start, "2026-12-05");
  assert.equal(PILOT.end, "2027-02-02");
  assert.equal(IMPACT.baseline.days, 30);
  assert.equal(IMPACT.pilot.days, 30);
  assert.equal(IMPACT.baseline.stops + IMPACT.pilot.stops, STOPS.length);   // every stop is in one window
});

test("impact by brief 140's rule (impact-1), the numbers the Python rule gives on the same stops", () => {
  assert.deepEqual(
    [IMPACT.baseline.stops, IMPACT.baseline.downtime_minutes, IMPACT.baseline.mttr_minutes, IMPACT.baseline.repeat_stops],
    [14, 1135, 81.1, 6]);
  assert.deepEqual(
    [IMPACT.pilot.stops, IMPACT.pilot.downtime_minutes, IMPACT.pilot.mttr_minutes, IMPACT.pilot.repeat_stops],
    [12, 555, 46.3, 3]);
  assert.equal(IMPACT.recovered_minutes_per_month, 580);
  assert.equal(IMPACT.from_faster_fixes, 417.9);
  assert.equal(IMPACT.from_fewer_stops, 162.1);
  assert.equal(IMPACT.dollars_per_month, 208_800);              // 580 min x $21,600/h / 60
  assert.equal(COST_PER_HOUR, 21_600);
});

test("the rule's edges: a repeat is at most 14 days after the same fault; half away from zero", () => {
  const s = (start: string, code = "F201") => ({ wo: start, machine: "Filler", code, start, minutes: 10, note: "" });
  assert.equal(repeatStops([s("2027-01-09T21:35"), s("2027-01-23T21:35")]), 1);    // exactly 14 days
  assert.equal(repeatStops([s("2027-01-09T21:35"), s("2027-01-23T21:36")]), 0);
  assert.equal(repeatStops([s("2027-01-09T21:35"), s("2027-01-10T00:00", "F310")]), 0);
  assert.equal(roundHalf(46.25), 46.3);
  assert.equal(roundHalf(-0.25), -0.3);
  assert.throws(() => computeImpact(STOPS.slice(0, 3), BASELINE, PILOT, 1), /no stops|too few/);
});

test("the 139 runbook's day-25 hand calculation still holds on the same stops", () => {
  assert.deepEqual(RUNBOOK.baseline, { stops: 14, minutes: 1135, mttr_hours: 1.35, repeat_pairs: 4 });
  assert.deepEqual(RUNBOOK.day25, { stops: 10, minutes: 470, mttr_hours: 0.78, repeat_pairs: 3 });
  assert.ok(read("../../docs/runbooks/pilot-rehearsal.md").includes("MTTR = 470 / 10 = 47 minutes = 0.783 hours"));
});

test("every surface is labelled Sample data and shows each number exactly as FACTS words it", () => {
  for (const s of SURFACES) {
    assert.equal(s.label, SAMPLE_LABEL, s.name);
    assert.ok(s.facts.length > 0, s.name);
    for (const f of s.facts) assert.equal(f.text, FACTS[f.fact], `${s.name}: ${f.label}`);
  }
  // The headline numbers are on Home, Results, the case study example and the tour, and nowhere differently.
  for (const key of ["mttr_before", "mttr_after", "recovered"] as const) {
    for (const s of [HOME, RESULTS, CASE_STUDY, TOUR]) {
      const shown = s.facts.filter((f) => f.fact === key).map((f) => f.text);
      assert.deepEqual(shown, [FACTS[key]], `${s.name} shows ${key}`);
    }
  }
  assert.equal(FACTS.mttr_before, "81.1 min");
  assert.equal(FACTS.mttr_after, "46.3 min");
  assert.equal(FACTS.recovered, "580 min a month");
  assert.equal(FACTS.dollars, "$208,800 a month");
  assert.equal(FACTS.pilot_window, "Jan 4, 2027 to Feb 2, 2027");
});

test("free text on a surface quotes only the story's numbers", () => {
  const minutes = new Set(Object.values(FACTS).flatMap((t) => [...t.matchAll(/([\d,.]+) min/g)].map((m) => m[1])));
  for (const s of SURFACES) {
    for (const t of s.text) {
      for (const m of t.matchAll(/([\d,.]+) min\b/g)) {
        const ok = minutes.has(m[1]) || STOPS.some((x) => String(x.minutes) === m[1]);
        assert.ok(ok, `${s.name}: "${m[0]}" is not a story number`);
      }
    }
  }
  assert.ok(TOUR.text[0].includes(FACTS.mttr_before) && TOUR.text[0].includes(FACTS.mttr_after) && TOUR.text[0].includes(FACTS.recovered));
});

test("use-case pages: five dated events on the same line, numbers computed from the same stops", () => {
  assert.deepEqual(USE_CASES.map((u) => u.id), USE_CASE_EVENTS.map((e) => e.id));
  const castKeys = new Set(CAST.map((c) => c.key));
  for (const u of USE_CASES) {
    const e = event(u.id);
    assert.ok(u.situation.includes(PLANT.label), u.id);
    assert.ok(e.date >= PILOT.start && e.date.slice(0, 10) <= PILOT.end, `${u.id} happens in the pilot`);
    for (const p of e.people) assert.ok(castKeys.has(p), `${u.id}: ${p}`);
    if ("work_order" in e) {
      const s = stop(e.work_order);
      assert.equal(s.machine, e.machine);
      assert.equal(s.code, e.fault_code);
      assert.equal(s.start, e.date);
    }
    for (const n of numbersFor(u.id)) assert.ok(n.source.kind === "benchmark" || DEMO_LABEL, n.key);
  }
  // Night shift and new tech: the stop's own minutes against the same fault's mean before the pilot.
  assert.equal(baselineMean("Filler", "F201"), 102.5);              // (95 + 110 + 100 + 105) / 4
  assert.equal(value("night-shift-filler-stop", "minutes_with"), "45 min");
  assert.equal(value("night-shift-filler-stop", "minutes_saved"), "57.5 min");
  assert.equal(value("night-shift-filler-stop", "dollars_saved"), "$20,700");
  assert.equal(value("new-tech-expert-retired", "minutes_with"), "40 min");
  assert.equal(value("new-tech-expert-retired", "minutes_saved"), "62.5 min");
  assert.equal(value("new-tech-expert-retired", "cited_sources"), "2");
  // ENBT: discontinued with none on the shelf, in the parsed filler and the storeroom.
  assert.equal(value("discontinued-ethernet-bridge", "on_shelf"), "0");
  assert.equal(value("discontinued-ethernet-bridge", "exposure_dollars"), "$172,800");   // 8 h x $21,600
  // Retrofit: the three head-4 C22 stops before the pilot, none after the January 7 swap.
  const r = event("retrofit-proves-itself") as { before: readonly string[]; not_this_head: readonly string[] };
  for (const wo of r.before) assert.ok(stop(wo).code === "C22" && stop(wo).start < PILOT.start, wo);
  for (const wo of r.not_this_head) assert.ok(/head 2/.test(stop(wo).note), wo);
  assert.equal(value("retrofit-proves-itself", "head4_before"), "3 stops, 230 min");
  assert.equal(value("retrofit-proves-itself", "downtime_cost_before"), "$82,800");
  // The cost the pages quote is the plant's own figure, the same one the results use.
  assert.ok(numbersFor("night-shift-filler-stop").some((n) => n.label.includes("$21,600/h")));
  assert.throws(() => storyNumbers("nope"));
});

test("the offline mock plant is the story's filler and storeroom", () => {
  assert.equal(MOCK_RESULT.controller?.name, (STORY_DATA.controller as { name: string }).name);
  const l5x = read("plc/L2_Filler.L5X");
  const modules = [...l5x.matchAll(/<Module Name="([^"]+)" CatalogNumber="([^"]+)"/g)].map((m) => [m[1], m[2]]);
  assert.deepEqual(MOCK_RESULT.devices.map((d) => [d.name, d.raw_catalog_number]), modules);
  const csv = read("spares/lakeside_storeroom_2027-01-04.csv").split(/\r?\n/).slice(1).filter(Boolean);
  for (const it of MOCK_ITEMS) {
    const row = csv.find((l) => l.startsWith(`${it.raw_catalog_number},`));
    assert.ok(row, it.raw_catalog_number);
    const cols = row.split(",");
    assert.equal(Number(cols[3]), it.qty_on_hand, `${it.raw_catalog_number} on hand`);
    assert.equal(cols[4], it.bin_location);
  }
  assert.equal(MOCK_ITEMS.find((i) => i.catalog_number === "1756-ENBT")?.qty_on_hand, 0);
});

test("the ROI calculator's example starts from the story's baseline", () => {
  const inp = roiExample(DEFAULT_INPUTS);
  assert.deepEqual([inp.cost_per_hour, inp.stops_per_month, inp.minutes_to_fix, inp.repeat_share_pct], [21_600, 14, 81.1, 42.9]);
  const r = calculateRoi(inp);
  assert.equal(r.cost_per_hour, COST_PER_HOUR);
  assert.equal(r.stops_per_year, 14 * 12);
});

test("no real company names; every person is invented and listed once", () => {
  const all = read("stops.json") + read("story.json");
  for (const real of ["Krones", "Sidel", "Coca", "Pepsi", "Anheuser", "Nestl", "Heineken", "Diageo", "Unilever"]) {
    assert.ok(!all.includes(real), real);
  }
  assert.ok(all.includes("invented"));
  assert.equal(new Set(CAST.map((c) => c.name)).size, CAST.length);
});
