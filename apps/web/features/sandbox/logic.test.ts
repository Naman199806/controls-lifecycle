import { test } from "node:test";
import assert from "node:assert/strict";
import { STEP_ORDER, citationLabel, countdown, nextStep, qtyLabel } from "./logic";
import * as M from "./mock";

test("countdown reads hours, minutes and expiry", () => {
  assert.equal(countdown(86_340), "23h 59m left");
  assert.equal(countdown(240), "4m left");
  assert.equal(countdown(20), "Under a minute left");
  assert.equal(countdown(0), "Expired");
  assert.equal(countdown(-5), "Expired");
});

test("guided path order and next step", () => {
  assert.deepEqual(STEP_ORDER, ["fault", "fix", "no-spare", "cockpit"]);
  assert.equal(nextStep("fault"), "fix");
  assert.equal(nextStep("cockpit"), null);
});

test("citation chip and quantities", () => {
  assert.equal(citationLabel({ file: "plc/FILLER2_MAIN_export.txt", locator: "rung 15" }), "FILLER2_MAIN_export.txt · rung 15");
  assert.equal(qtyLabel(null), "not filled in");
  assert.equal(qtyLabel(0), "0");
});

test("offline mock: every step is cited, nothing says compatible, asks run out", () => {
  const s = M.mockCreate();
  assert.equal(s.synthetic, true);
  for (const id of STEP_ORDER.filter((x) => x !== "cockpit")) assert.ok(M.mockStep(id).citations.length > 0, id);
  const noSpare = M.mockStep("no-spare");
  assert.equal(noSpare.spare?.on_hand, 0);
  assert.ok(!/\bcompatible\b/i.test(noSpare.body.replace("not a compatibility", "")));
  assert.deepEqual(M.mockSession().visited, ["fault", "fix", "no-spare"]);
  for (let i = 0; i < 20; i++) M.mockAsk("spare");
  assert.throws(() => M.mockAsk("spare"));
});
