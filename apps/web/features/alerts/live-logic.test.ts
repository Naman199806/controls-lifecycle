import assert from "node:assert/strict";
import { test } from "node:test";
import { countLabel, departmentNote, needsAction, ordered, unitLabel, whyLine } from "./live-logic";
import type { LiveAlert } from "./live-types";

const A = (over: Partial<LiveAlert>): LiveAlert => ({
  id: "x", kind: "long_stop", label: "Stopped longer than usual", title: "t", state: "open", count: 1,
  first_at: "2026-12-07T10:00:00Z", last_at: "2026-12-07T10:00:00Z", value: 30, threshold: 12, unit: "minute", why: "",
  source_id: "LIVE-STOP-1", source: "p90", link: "/", department: "maintenance", sent_to: [], snoozed_until: null, ...over,
});

test("says the count only when it fired more than once", () => {
  assert.equal(countLabel(A({ count: 1 })), null);
  assert.equal(countLabel(A({ count: 6 })), "6 times in the hour");
});

test("words value against threshold", () => {
  assert.equal(whyLine(A({})), "30 min against 12 min");
  assert.equal(whyLine(A({ unit: "percent", value: 61.4, threshold: 75 })), "61.4% against 75%");
  assert.equal(unitLabel("time", 3), "3 times");
});

test("orders open first", () => {
  const got = ordered([A({ id: "r", state: "resolved" }), A({ id: "o", state: "open" }), A({ id: "a", state: "acknowledged" })]);
  assert.deepEqual(got.map((x) => x.id), ["o", "a", "r"]);
  assert.equal(needsAction(got[0]), true);
  assert.equal(needsAction(got[2]), false);
});

test("names departments with nobody on shift", () => {
  assert.equal(departmentNote([]), null);
  assert.ok(String(departmentNote(["maintenance"])).includes("Nobody on shift in maintenance"));
});
