import { test } from "node:test";
import assert from "node:assert/strict";
import { DEMO_STEPS, DEMO_TOUR_STEP_COUNT, demoStepsFor } from "./demo-steps";
import { tourModeRequested } from "./machine";
import { DEMO_TENANT, SAMPLE_LABEL } from "../demo";

test("the sales demo has exactly 8 stops, in the story's order", () => {
  assert.equal(DEMO_STEPS.length, 8);
  assert.equal(DEMO_TOUR_STEP_COUNT, 8);
  assert.deepEqual(DEMO_STEPS.map((s) => s.id), [
    "live-floor", "act-now", "last-fix", "work-order", "weekly-review", "explained-number", "pilot-scorecard", "trust",
  ]);
});

test("every stop has a page, a target, and presenter notes with something to say and a question to ask", () => {
  for (const s of DEMO_STEPS) {
    assert.match(s.path as string, /^\//, s.id);
    assert.ok(s.target.length > 0, s.id);
    assert.ok(s.notes && s.notes.say.length > 20 && s.notes.ask.trim().endsWith("?"), `${s.id} notes`);
  }
});

test("stop ids and paths are unique, so Back and Next never loop", () => {
  assert.equal(new Set(DEMO_STEPS.map((s) => s.id)).size, 8);
  assert.equal(new Set(DEMO_STEPS.map((s) => s.path)).size, 8);
});

test("the demo order is the same for every role", () => {
  assert.deepEqual(demoStepsFor().map((s) => s.id), DEMO_STEPS.map((s) => s.id));
});

test("?tour=demo starts the sales demo, ?tour=1 the first-day tour, anything else nothing", () => {
  assert.equal(tourModeRequested("?tour=demo"), "demo");
  assert.equal(tourModeRequested("tour=demo&x=1"), "demo");
  assert.equal(tourModeRequested("?tour=1"), "first-day");
  assert.equal(tourModeRequested("?tour=0"), null);
  assert.equal(tourModeRequested(""), null);
});

test("the demo has its own tenant and says Sample plant", () => {
  assert.equal(SAMPLE_LABEL, "Sample plant");
  assert.match(DEMO_TENANT.id, /^[0-9a-f-]{36}$/);
  assert.match(DEMO_TENANT.name, /sample data/);
});
