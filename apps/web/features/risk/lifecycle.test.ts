import { test } from "node:test";
import assert from "node:assert/strict";
import { atRiskShare, countStatuses, lifecycleOf, worstStatus } from "./lifecycle";

test("demo table only applies in mock mode", () => {
  assert.equal(lifecycleOf("1756-L61", true).status, "discontinued");
  assert.equal(lifecycleOf("1756-L61", false).status, "unknown");
  assert.equal(lifecycleOf("NOT-A-PART", true).status, "unknown");
});

test("worst status ranks discontinued over everything and unknown over active", () => {
  assert.equal(worstStatus([]), null);
  assert.equal(worstStatus(["active", "unknown"]), "unknown");
  assert.equal(worstStatus(["active_mature", "end_of_life", "active"]), "end_of_life");
  assert.equal(worstStatus(["end_of_life", "discontinued"]), "discontinued");
});

test("at-risk share counts EOL plus discontinued", () => {
  const c = countStatuses(["active", "end_of_life", "discontinued", "unknown"]);
  assert.equal(c.end_of_life, 1);
  assert.equal(atRiskShare(c), 0.5);
  assert.equal(atRiskShare(countStatuses([])), 0);
});
