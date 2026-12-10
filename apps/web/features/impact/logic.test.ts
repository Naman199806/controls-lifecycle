import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { ImpactInputError, computeImpact, dollarsText, impactHeadline, minutesText, roundHalf, type ImpactCaseIn } from "./logic";
import { DEMO_IMPACT } from "./demo";

type Vector = { inputs: ImpactCaseIn & { name: string }; expected: unknown };
const vectors: Vector[] = JSON.parse(readFileSync(join(process.cwd(), "features/impact/impact-vectors.json"), "utf8"));

test("mirror reproduces every golden vector from rules.impact, field for field", () => {
  assert.ok(vectors.length >= 5);
  for (const v of vectors) assert.deepEqual(computeImpact(v.inputs), v.expected, v.inputs.name);
});

test("worked example from docs/impact-method.md", () => {
  const stops = (first: string, n: number, minutes: number) => Array.from({ length: n }, (_, i) => {
    const t = Date.parse(`${first}T06:00:00Z`) + i * 2 * 86_400_000;
    return { start: new Date(t).toISOString(), end: new Date(t + minutes * 60_000).toISOString(), machine: `M${i}`, fault_code: "F1" };
  });
  const r = computeImpact({ baseline: ["2026-10-01", "2026-10-30"], pilot: ["2026-10-31", "2026-11-29"],
    stops: [...stops("2026-10-01", 10, 60), ...stops("2026-10-31", 10, 45)], plant_cost_per_hour: 12_000 });
  assert.equal(r.recovered_minutes_per_month, 150);
  assert.equal(r.dollars_per_month, 30_000);
  assert.equal(impactHeadline(r), "150.0 downtime minutes recovered per month (MTTR 60.0 -> 45.0 min, repeat stops 0 -> 0)");
});

test("bad windows are refused like the Python rule", () => {
  assert.throws(() => computeImpact({ baseline: ["2026-10-01", "2026-10-30"], pilot: ["2026-10-20", "2026-11-20"] }), ImpactInputError);
  assert.throws(() => computeImpact({ baseline: ["2026-10-02", "2026-10-01"], pilot: ["2026-11-01", "2026-11-30"] }), ImpactInputError);
});

test("rounding is half away from zero and text helpers match the rule", () => {
  assert.equal(roundHalf(0.25), 0.3);
  assert.equal(roundHalf(-0.25), -0.3);
  assert.equal(Object.is(roundHalf(-0.04), -0), false);
  assert.equal(minutesText(1440), "1,440.0");
  assert.equal(minutesText(null), "n/a");
  assert.equal(dollarsText(-4500), "-$4,500");
});

test("demo impact is computed by the mirror and shows a flagged check", () => {
  assert.equal(DEMO_IMPACT.status, "ok");
  assert.ok(DEMO_IMPACT.checks.some((c) => !c.ok));
  assert.equal(DEMO_IMPACT.cost.basis, "benchmark");
});
