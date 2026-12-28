import assert from "node:assert/strict";
import { test } from "node:test";
import { translator } from "../../lib/i18n/index";
import { message, steps } from "./logic";
import { sample } from "./mock";

const en = translator("en");
const es = translator("es");

test("the same sentences as the notice", () => {
  assert.equal(message({ code: "disk_filling", values: { free_gb: 10, days: 5 } }, en), "Disk full in about 5 days at this rate (10.0 GB free).");
  assert.equal(message({ code: "restarts", values: { count: 4, near: "2:00", power: 4, crash: 0 } }, en),
    "Restarted 4 times this week, always near 2:00. The PC went off without shutting down 4 times.");
  assert.equal(message({ code: "service_manual", values: { restart_pending: true } }, en),
    "Will not start after a restart: the collector's service is set to manual start. A restart is waiting on this PC.");
});

test("every code has a sentence and three steps in both languages", () => {
  for (const code of ["disk_full", "disk_filling", "disk_low", "crash_loop", "restarts", "service_manual", "service_disabled", "service_missing"]) {
    for (const t of [en, es]) {
      const values = { free_gb: 1, days: 0.5, count: 3, near: null, power: 1, crash: 2 };
      assert.doesNotMatch(message({ code, values }, t), /plant_pc\.|\{/);
      const got = steps(code, t);
      assert.equal(got.length, 3);
      for (const s of got) assert.doesNotMatch(s, /^plant_pc\./);
    }
  }
});

test("the sample shows a problem, a fine PC and one that does not report", () => {
  assert.deepEqual(sample().items.map((i) => i.state), ["problem", "ok", "not_reported"]);
});
