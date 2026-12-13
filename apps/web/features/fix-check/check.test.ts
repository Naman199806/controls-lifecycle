import assert from "node:assert/strict";
import { test } from "node:test";
import { checkFix, matchesFault, type StopEvent } from "./check";

const ev = (day: string, faults = ["JAM"], minutes = 10): StopEvent => ({ at: `${day}T08:00:00Z`, minutes, faults });
const days = (from: string, n: number) => Array.from({ length: n }, (_, i) => new Date(Date.parse(from) + i * 86_400_000).toISOString().slice(0, 10));
const BEFORE5 = ["2026-11-20", "2026-11-22", "2026-11-25", "2026-11-28", "2026-11-30"].map((d) => ev(d));

test("matches a fault by code or text, ignoring case", () => {
  assert.ok(matchesFault(ev("2026-11-01", ["JAM", "Bottle jam"]), "bottle JAM"));
  assert.ok(!matchesFault(ev("2026-11-01", ["JAM"]), "CAPJAM"));
  assert.ok(!matchesFault(ev("2026-11-01", ["JAM"]), " "));
});

test("working: no repeats in the full 14 days", () => {
  const r = checkFix({ fault: "JAM", doneAt: "2026-12-01T10:00:00Z", now: "2026-12-15T09:00:00Z", events: BEFORE5 });
  assert.equal(r.state, "working");
  assert.equal(r.text, "Working: 0 repeats in 14 days (was 5).");
  assert.equal(r.minutesSaved, 50);
});

test("too early: fewer than 14 days have passed", () => {
  const r = checkFix({ fault: "JAM", doneAt: "2026-12-01T10:00:00Z", now: "2026-12-04T09:00:00Z", events: BEFORE5 });
  assert.equal(r.state, "too_early");
  assert.equal(r.elapsed, 3);
  assert.match(r.text, /^Too early: 3 of 14 days/);
  assert.equal(r.minutesSaved, 11); // 50/14*3 = 10.7
});

test("not working: 4 repeats in 14 days against 5", () => {
  const after = ["2026-12-02", "2026-12-05", "2026-12-09", "2026-12-12"].map((d) => ev(d));
  const r = checkFix({ fault: "JAM", doneAt: "2026-12-01T10:00:00Z", now: "2026-12-20T09:00:00Z", events: [...BEFORE5, ...after] });
  assert.equal(r.state, "not_working");
  assert.equal(r.text, "Not working: 4 repeats in 14 days (was 5).");
  assert.equal(r.minutesSaved, 10);
});

test("exactly half or fewer is working; a bit fewer is not", () => {
  const two = ["2026-12-02", "2026-12-03"].map((d) => ev(d));
  assert.equal(checkFix({ fault: "JAM", doneAt: "2026-12-01", now: "2026-12-20", events: [...BEFORE5.slice(0, 4), ...two] }).state, "working");
  assert.equal(checkFix({ fault: "JAM", doneAt: "2026-12-01", now: "2026-12-20", events: [...BEFORE5, ...two, ev("2026-12-04")] }).state, "not_working");
});

test("windows are equal length and only count the same fault", () => {
  const events = [ev("2026-11-16"), ev("2026-11-17"), ev("2026-11-30", ["CAPJAM"]), ev("2026-12-20")];
  const r = checkFix({ fault: "JAM", doneAt: "2026-12-01", now: "2026-12-30", events });
  assert.equal(r.before.stops, 1); // 16 Nov is outside the 14 days before; 17 Nov is inside
  assert.equal(r.after.stops, 0); // 20 Dec is outside the 14 days after
});

test("the day it was done counts as after; a stop dated in the future does not count", () => {
  const r = checkFix({ fault: "JAM", doneAt: "2026-12-01T23:00:00Z", now: "2026-12-05", events: [...BEFORE5, ev("2026-12-01"), ev("2026-12-09")] });
  assert.equal(r.after.stops, 1);
});

test("MTTR is minutes per stop in each window", () => {
  const r = checkFix({ fault: "JAM", doneAt: "2026-12-01", now: "2026-12-20", events: [ev("2026-11-20", ["JAM"], 30), ev("2026-11-21", ["JAM"], 50), ev("2026-12-05", ["JAM"], 20)] });
  assert.equal(r.before.mttr, 40);
  assert.equal(r.after.mttr, 20);
  assert.equal(r.after.minutes, 20);
});

test("no stops before: nothing to compare, and never a claim", () => {
  const r = checkFix({ fault: "JAM", doneAt: "2026-12-01", now: "2026-12-30", events: [] });
  assert.equal(r.state, "no_baseline");
  assert.equal(r.minutesSaved, 0);
});

test("done today is 0 of 14 days", () => {
  const r = checkFix({ fault: "JAM", doneAt: "2026-12-13T09:00:00Z", now: "2026-12-13T15:00:00Z", events: BEFORE5.map((e, i) => ev(days("2026-12-01", 5)[i])) });
  assert.equal(r.elapsed, 0);
  assert.match(r.text, /^Too early: 0 of 14 days/);
});
