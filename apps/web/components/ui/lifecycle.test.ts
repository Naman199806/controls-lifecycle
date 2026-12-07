import { test } from "node:test";
import assert from "node:assert/strict";
import { LIFECYCLE_LABEL, LIFECYCLE_STATUSES, toLifecycleStatus } from "./lifecycle";

test("canonical keys map to themselves", () => {
  for (const s of LIFECYCLE_STATUSES) assert.equal(toLifecycleStatus(s), s);
});

test("vendor wording maps to the five statuses", () => {
  const cases: [string | null | undefined, string][] = [
    ["Active", "active"],
    ["  ACTIVE ", "active"],
    ["Active Mature", "active_mature"],
    ["active-mature", "active_mature"],
    ["End of Life", "end_of_life"],
    ["end-of-life", "end_of_life"],
    ["EOL", "end_of_life"],
    ["End of Sale", "end_of_life"],
    ["Discontinued", "discontinued"],
    ["Obsolete", "discontinued"],
    ["silent", "discontinued"],
  ];
  for (const [raw, want] of cases) assert.equal(toLifecycleStatus(raw), want, String(raw));
});

test("missing or unrecognised values are unknown, never a guess", () => {
  for (const raw of [null, undefined, "", "   ", "in production?", "activ"]) {
    assert.equal(toLifecycleStatus(raw), "unknown", String(raw));
  }
});

test("every status has a sentence-case label", () => {
  for (const s of LIFECYCLE_STATUSES) assert.match(LIFECYCLE_LABEL[s], /^[A-Z]/);
});
