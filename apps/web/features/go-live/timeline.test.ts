import { test } from "node:test";
import assert from "node:assert/strict";
import { buildChecklist } from "./checklist";
import { emptyFacts } from "./checklist-mock";
import { PLANT_PROMISES, TIMELINE, coveredItems, taskCount } from "./timeline";

test("the day has four parts in order: morning, midday, afternoon, next day", () => {
  assert.deepEqual(TIMELINE.map((b) => b.when), ["Morning", "Midday", "Afternoon", "Next day"]);
  for (const b of TIMELINE) { assert.ok(b.goal && b.who && b.tasks.length > 0, b.id); }
  assert.equal(taskCount(), 12);
});

test("every checklist item appears in the timeline, so the schedule and the checklist cannot drift apart", () => {
  const keys = buildChecklist(emptyFacts()).items.map((i) => i.key);
  const covered = new Set(coveredItems());
  assert.deepEqual(keys.filter((k) => !covered.has(k)), []);
  for (const c of covered) assert.ok(keys.includes(c as never), `unknown item ${c}`);
});

test("data goes in read-only with plant IT, and the plant is told so", () => {
  assert.match(TIMELINE[1].title, /read-only/i);
  assert.match(TIMELINE[1].who, /plant IT/);
  assert.ok(PLANT_PROMISES.some((p) => /only reads/.test(p)));
});
