import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { DEMO_LINE_KPIS } from "../kpis/demo-data";
import type { LineKpis } from "../kpis/types";
import {
  ASSUMPTION_LABEL, DEFAULT_INPUTS, RoiInputError, baselineFromLine, calculateRoi, inputsFromBaseline, parseNumber,
} from "./logic";
import type { RoiInputs } from "./types";

type Vector = { inputs: Partial<RoiInputs> & Record<string, unknown>; expected: Record<string, unknown> };
const vectors: Vector[] = JSON.parse(readFileSync(join(process.cwd(), "features/roi/roi-vectors.json"), "utf8"));

test("mirror reproduces every golden vector from rules.roi", () => {
  assert.ok(vectors.length >= 6);
  for (const v of vectors) {
    const r = calculateRoi({ ...DEFAULT_INPUTS, cost_per_hour: null, ...v.inputs } as RoiInputs);
    const got = {
      cost_per_hour: r.cost_per_hour, downtime_hours_today: r.downtime_hours_today,
      downtime_cost_today: r.downtime_cost_today, downtime_hours_after: r.downtime_hours_after,
      saving_per_year: r.saving_per_year, price_per_year: r.price_per_year, payback_weeks: r.payback_weeks,
      half_saving_per_year: r.sensitivity.saving_per_year, half_payback_weeks: r.sensitivity.payback_weeks,
      sensitivity_text: r.sensitivity.text, payback_text: r.payback_text,
    };
    assert.deepEqual(got, v.expected, JSON.stringify(v.inputs));
  }
});

test("worked example: two lines at $10,000 an hour", () => {
  const r = calculateRoi({ ...DEFAULT_INPUTS, industry: "custom", cost_per_hour: 10_000, repeat_share_pct: 40, lines: 2 });
  assert.equal(r.downtime_cost_today, 2_400_000);
  assert.equal(r.saving_per_year, 672_000);
  assert.equal(r.price_per_year, 9_000);
  assert.equal(r.payback_weeks, 0.7);
  assert.equal(r.cost_source.source_id, "plant");
  assert.ok(r.assumptions.every((a) => a.label === ASSUMPTION_LABEL));
});

test("industry default is cited and the automotive figure stays with automotive", () => {
  const r = calculateRoi({ ...DEFAULT_INPUTS, industry: "fmcg" });
  assert.equal(r.cost_per_hour, 36_000);
  assert.match(r.cost_source.url ?? "", /^https:\/\/blog\.siemens\.com\//);
  assert.equal(calculateRoi(DEFAULT_INPUTS).cost_per_hour, 10_000);
});

test("bad inputs name their field", () => {
  assert.throws(() => calculateRoi({ ...DEFAULT_INPUTS, repeat_share_pct: 120 }),
    (e: unknown) => e instanceof RoiInputError && e.field === "repeat_share_pct");
  assert.throws(() => calculateRoi({ ...DEFAULT_INPUTS, industry: "custom", cost_per_hour: null }),
    (e: unknown) => e instanceof RoiInputError && e.field === "cost_per_hour");
  assert.throws(() => calculateRoi({ ...DEFAULT_INPUTS, lines: 1.5 }),
    (e: unknown) => e instanceof RoiInputError && e.field === "lines");
});

test("baseline comes from the line's own stops and its cost setting", () => {
  const b = baselineFromLine(DEMO_LINE_KPIS, 12_000, "Plant controller, 2026 budget");
  assert.ok(b);
  const events = DEMO_LINE_KPIS.pareto_reason.reduce((a, r) => a + r.events, 0);
  assert.equal(b.events, events);
  assert.equal(b.stops_per_month, Math.round((events * 30 / DEMO_LINE_KPIS.window.days) * 10) / 10);
  assert.ok(b.minutes_to_fix > 0 && b.repeat_share_pct >= 0 && b.repeat_share_pct <= 100);
  const inp = inputsFromBaseline(b);
  assert.equal(inp.industry, "custom");
  assert.equal(inp.cost_per_hour, 12_000);
  assert.equal(inp.fix_time_reduction_pct, 20);
  assert.ok(calculateRoi(inp).downtime_cost_today > 0);
});

test("baseline arithmetic on a small synthetic line", () => {
  const kpis = {
    ...DEMO_LINE_KPIS, line: { id: "l1", name: "Line 1" }, window: { start: "", end: "", days: 10 },
    pareto_reason: [
      { ...DEMO_LINE_KPIS.pareto_reason[0], events: 3, minutes: 60 },
      { ...DEMO_LINE_KPIS.pareto_reason[0], events: 1, minutes: 20 },
    ],
  } as LineKpis;
  const b = baselineFromLine(kpis, null, "")!;
  assert.equal(b.stops_per_month, 12);        // 4 stops in 10 days -> 12 per 30 days
  assert.equal(b.minutes_to_fix, 20);         // 80 min / 4
  assert.equal(b.repeat_share_pct, 50);       // 2 of the 4 stops repeat a reason
  assert.equal(inputsFromBaseline(b).industry, DEFAULT_INPUTS.industry);   // no cost on the line: keep the industry
});

test("no downtime events gives no baseline", () => {
  assert.equal(baselineFromLine({ ...DEMO_LINE_KPIS, pareto_reason: [] }, 1000, "x"), null);
  assert.deepEqual(inputsFromBaseline(null), DEFAULT_INPUTS);
});

test("form numbers", () => {
  assert.equal(parseNumber(" 12.5 "), 12.5);
  assert.equal(parseNumber(""), null);
  assert.ok(Number.isNaN(parseNumber("abc")));
});
