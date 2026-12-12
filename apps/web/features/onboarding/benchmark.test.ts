import assert from "node:assert/strict";
import test from "node:test";
import { DOWNTIME_BENCHMARK } from "../../lib/downtime-benchmark";
import { DEMO_IMPACT } from "../impact/demo";
import { DEMO_HEALTH, DEMO_ONBOARDING, DEMO_QUEUE } from "./pilot-demo";

test("Results and the onboarding tracker use the same benchmark cost per hour, labelled as a benchmark", () => {
  assert.equal(DOWNTIME_BENCHMARK.cost_per_hour, 36_000);
  assert.equal(DEMO_IMPACT.cost.basis, "benchmark");
  assert.equal(DEMO_IMPACT.cost.cost_per_hour, DOWNTIME_BENCHMARK.cost_per_hour);
  for (const c of [DEMO_ONBOARDING.cost_per_hour, DEMO_HEALTH.cost_per_hour, DEMO_QUEUE.cost_per_hour]) assert.equal(c, 36_000);
  assert.match(DEMO_ONBOARDING.cost_source, /^Benchmark/);
});

test("queue costs are hours times the benchmark", () => {
  for (const i of DEMO_QUEUE.items) assert.equal(i.impact_cost, i.impact_hours * DOWNTIME_BENCHMARK.cost_per_hour);
});
