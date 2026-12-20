import { test } from "node:test";
import assert from "node:assert/strict";
import { age, budgetLeft, budgetTone, clockLabel, p95Label, percent } from "./logic";

test("age of a value", () => {
  assert.equal(age(null), "no data yet");
  assert.equal(age(12), "12 s");
  assert.equal(age(600), "10 min");
  assert.equal(age(3 * 3600), "3 h");
  assert.equal(age(3 * 86_400), "3 d");
});

test("budget left: untouched, partly spent, overspent", () => {
  assert.equal(budgetLeft(1), "100% left");
  assert.equal(budgetLeft(0.5), "50% left");
  assert.equal(budgetLeft(-0.4), "overspent");
  assert.equal(budgetLeft(null), "no traffic yet");
  assert.equal(budgetTone(-0.4), "danger");
  assert.equal(budgetTone(0.2), undefined);
});

test("percent, p95 and clock", () => {
  assert.equal(percent(0.995, 1), "99.5%");
  assert.equal(percent(null), "no data");
  assert.equal(p95Label(0.25, false), "250 ms");
  assert.equal(p95Label(null, true), "over 10 s");
  assert.equal(clockLabel(0.3), "+0.3 s");
  assert.equal(clockLabel(-4.2), "−4.2 s");
  assert.equal(clockLabel(null), "not measured");
});
