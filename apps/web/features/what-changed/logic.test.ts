import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { changeBadge, changeTone, dayLabel, driverHref, hasChange, listedChanges, weekLabel } from "./logic";
import type { WhatChanged } from "./types";

// The offline sample is the API's real answer for the synthetic line (pinned by
// services/api/tests/test_what_changed_routes.py::test_web_sample_matches_the_rules).
const SAMPLE: WhatChanged = JSON.parse(readFileSync(join(import.meta.dirname, "sample.json"), "utf8"));

test("the sample card is the brief's card, from the rule", () => {
  assert.equal(SAMPLE.result.card.text,
    "Downtime up 38% (212 to 293 min): Filler E-101 tripled after a PLC change on Dec 3 (rung 14, by J. Diaz).");
  assert.equal(SAMPLE.result.card.label, "Rule result");
  assert.ok(hasChange(SAMPLE));
});

test("dates are UTC days", () => {
  assert.equal(dayLabel("2026-12-03"), "Dec 3");
  assert.equal(dayLabel("2026-01-31T23:00:00Z"), "Jan 31");
  assert.equal(weekLabel(SAMPLE), "Dec 4 to Dec 10, against the 28 days before");
});

test("badges and tones", () => {
  const [down] = SAMPLE.result.changes;
  assert.equal(changeBadge(down), "+38%");
  assert.equal(changeTone(down), "danger");
  assert.equal(changeBadge({ ...down, pct: null }), "New");
  assert.equal(changeBadge({ ...down, direction: "down", pct: -41.4 }), "−41%");
  assert.equal(changeTone({ ...down, direction: "down" }), "success");
});

test("driver links go to the machine's pages", () => {
  const d = SAMPLE.result.changes[0].drivers;
  assert.equal(driverHref(d[1], SAMPLE.machine_ids), "/machines/m-1/changes");
  assert.equal(driverHref(d[0], SAMPLE.machine_ids), "/machines/m-1/downtime");
  assert.equal(driverHref({ ...d[1], machine: "Unknown" }, SAMPLE.machine_ids), null);
});

test("the headline change is listed first", () => {
  const keys = listedChanges(SAMPLE).map((c) => c.key);
  assert.equal(keys[0], SAMPLE.result.card.change_key);
  assert.equal(listedChanges(SAMPLE, 1).length, 1);
});

test("no change: no headline", () => {
  const none: WhatChanged = { ...SAMPLE, result: { ...SAMPLE.result, changes: [], card: { ...SAMPLE.result.card, change_key: null } } };
  assert.equal(hasChange(none), false);
  assert.deepEqual(listedChanges(none), []);
});
