import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { DEMO_LINE, DEMO_TENANT, DEMO_STORY } from "../demo";

const seed = JSON.parse(readFileSync(new URL("../../../../demo/sample_plant.json", import.meta.url), "utf8"));

test("the story has two lines, one of them with the cap press jam", () => {
  assert.equal(DEMO_STORY.lines.length, 2);
  assert.ok(DEMO_STORY.lines.some((l) => l.id === DEMO_LINE.id && l.jams === "Cap press"));
});

test("the story arc: jam, voice-captured fix, minutes back over 3 weeks, weekly review closes it", () => {
  assert.deepEqual(DEMO_STORY.beats.map((b) => b.id), ["jam", "voice-fix", "minutes-back", "weekly-review"]);
  assert.equal(DEMO_STORY.weeksOfRecovery, 3);
});

test("a separate demo tenant: the demo never shares an id with a customer's", () => {
  assert.equal(DEMO_TENANT.id, seed.tenant_id);
  assert.equal(DEMO_TENANT.name, seed.tenant_name);
});

test("the seed file and the web story agree on lines and beats", () => {
  assert.deepEqual(seed.lines.map((l: { id: string }) => l.id), DEMO_STORY.lines.map((l) => l.id));
  assert.deepEqual(seed.beats.map((b: { id: string }) => b.id), DEMO_STORY.beats.map((b) => b.id));
  assert.equal(seed.weeks_of_recovery, DEMO_STORY.weeksOfRecovery);
  assert.equal(seed.label, "Sample plant");
});
