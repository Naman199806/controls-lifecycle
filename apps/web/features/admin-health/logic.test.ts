import { test } from "node:test";
import assert from "node:assert/strict";
import { ago, oldestLine, percent, seconds, slowestLine } from "./logic";

const NOW = Date.parse("2026-12-18T12:00:00Z");

test("age of the last contact", () => {
  assert.equal(ago(null, NOW), "never");
  assert.equal(ago("2026-12-18T11:59:30Z", NOW), "just now");
  assert.equal(ago("2026-12-18T11:50:00Z", NOW), "10 min ago");
  assert.equal(ago("2026-12-18T09:00:00Z", NOW), "3 h ago");
  assert.equal(ago("2026-12-10T12:00:00Z", NOW), "8 d ago");
  assert.equal(ago("2026-12-19T12:00:00Z", NOW), "just now");
});

test("numbers read plainly", () => {
  assert.equal(seconds(4200), "4.2 s");
  assert.equal(percent(0), "0%");
  assert.equal(percent(0.034), "3.4%");
  assert.equal(percent(0.15), "15%");
  assert.equal(slowestLine([]), "No data yet");
  assert.equal(slowestLine([{ route: "/lines", kind: "web", p95_ms: 2500, samples: 3, slow: true }]), "/lines 2.5 s");
});

test("oldest raw reading against the setting", () => {
  assert.equal(oldestLine({ raw_days: 30, oldest_reading: "2026-12-06T12:00:00Z" }, NOW), "12 of 30 days");
  assert.equal(oldestLine({ raw_days: 30, oldest_reading: null }, NOW), "none held");
  assert.equal(oldestLine({ raw_days: null, oldest_reading: null }, NOW), "not read");
});
