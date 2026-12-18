import assert from "node:assert/strict";
import { test } from "node:test";
import { barExtent, nextIndex, placeEvents, pointText, toTable, type ChartSeries } from "./spec";
import { linear, niceTicks, plantClock, thinLabels, timeTicks, valueDomain } from "./scale";
import { formatMetric } from "../../features/metric-source/format";

test("bars start at zero, even when every value is far from it", () => {
  const d = valueDomain([880, 910, 940], { kind: "bars" });
  assert.equal(d.min, 0);
  assert.ok(d.max >= 940);
  assert.equal(barExtent(0, d.max), 0);
  assert.equal(barExtent(d.max / 2, d.max), 0.5);
  assert.equal(barExtent(null, d.max), 0);
});

test("a line is zero-based unless zoomed, a goal stays on the axis, a percentage is capped at 100", () => {
  assert.equal(valueDomain([60, 70], { kind: "line" }).min, 0);
  assert.ok(valueDomain([60, 70], { kind: "line", zoom: true }).min > 0);
  assert.ok(valueDomain([10, 20], { kind: "line", include: [85] }).max >= 85);
  assert.equal(valueDomain([60, 70], { kind: "line", cap: 100 }).max, 100);
  assert.ok(valueDomain([], { kind: "bars" }).max > 0);
});

test("nice ticks land on round numbers and cover the range", () => {
  assert.deepEqual(niceTicks(0, 100, 4), [0, 25, 50, 75, 100].map((n) => n)); // 25 = 2.5 x 10
  const t = niceTicks(0, 940);
  assert.ok(t[0] === 0 && t[t.length - 1] >= 940);
});

test("y scale runs upward and x scale is left to right", () => {
  const y = linear({ min: 0, max: 100 }, 200, 0);
  assert.equal(y(0), 200);
  assert.equal(y(100), 0);
  const x = linear({ min: 10, max: 20 }, 0, 100);
  assert.ok(x(11) < x(19));
});

test("ticks follow plant time and shift starts, not the browser's zone", () => {
  // 2026-03-02 00:00 in Chicago (UTC-6, standard time) to the next midnight.
  const start = Date.UTC(2026, 2, 2, 6, 0);
  const ticks = timeTicks(start, start + 86_400_000, { tz: "America/Chicago", shiftStarts: ["06:00", "14:00", "22:00"] });
  assert.deepEqual(ticks.map((t) => t.label), ["06:00", "14:00", "22:00"]);
  assert.equal(ticks[0].major, true);
  assert.deepEqual(ticks.map((t) => plantClock(t.t, "America/Chicago").hhmm), ["06:00", "14:00", "22:00"]);
  assert.ok(ticks[0].t < ticks[1].t && ticks[1].t < ticks[2].t);
  const week = timeTicks(start, start + 7 * 86_400_000, { tz: "America/Chicago" });
  assert.ok(week.length >= 7 && week.length <= 8);
  assert.deepEqual(timeTicks(5, 5, { tz: "UTC" }), []);
});

test("label thinning keeps the last label and never more than the limit", () => {
  const keep = thinLabels(30, 6);
  assert.equal(keep[29], true);
  assert.ok(keep.filter(Boolean).length <= 6);
  assert.deepEqual(thinLabels(3, 6), [true, true, true]);
});

const series: ChartSeries[] = [
  { key: "a", label: "Line 1", points: [{ key: "d1", label: "Mon 2", value: 71.234, status: "live" }, { key: "d2", label: "Tue 3", value: null }] },
  { key: "b", label: "Plant", reference: true, points: [{ key: "d1", label: "Mon 2", value: 80 }, { key: "d2", label: "Tue 3", value: 82.5 }] },
];

test("the table shows the same numbers as the tooltips, one row per point", () => {
  const t = toTable(series, "%");
  assert.deepEqual(t.columns, ["Period", "Line 1", "Plant"]);
  assert.equal(t.rows.length, 2);
  for (const s of series) for (const p of s.points) {
    const cell = t.rows[s.points.indexOf(p)][1 + series.indexOf(s)];
    assert.equal(cell, formatMetric(p.value, "%"));
    assert.ok(pointText(p, "%").includes(cell));
  }
  assert.equal(t.rows[1][1], "No data yet");
});

test("a tooltip names unit and data status when the number is not fully live", () => {
  assert.equal(pointText({ key: "k", label: "Mon", value: 12 }, "min"), "Mon: 12 min");
  assert.match(pointText({ key: "k", label: "Mon", value: 12, status: "partial" }, "min"), /Partial/);
  assert.match(pointText({ key: "k", label: "Mon", value: 3, note: "2 stops" }, "min"), /2 stops/);
});

test("event markers stay inside the plot, in time order, and crowded ones take separate lanes", () => {
  const x = linear({ min: 0, max: 100 }, 0, 400);
  const ev = [
    { key: "a", kind: "pm" as const, t: 50, label: "PM" },
    { key: "b", kind: "changeover" as const, t: 51, label: "CO" },
    { key: "c", kind: "book" as const, t: 200, label: "outside" },
    { key: "d", kind: "project" as const, t: 10, label: "P" },
  ];
  const placed = placeEvents(ev, x, 400);
  assert.deepEqual(placed.map((p) => p.key), ["d", "a", "b"]);
  assert.ok(placed.every((p) => p.x >= 0 && p.x <= 400));
  assert.notEqual(placed[1].lane, placed[2].lane);
  assert.equal(placed[0].x, 40);
});

test("keyboard: arrows move between points and stop at the ends", () => {
  assert.equal(nextIndex(0, "ArrowRight", 3), 1);
  assert.equal(nextIndex(2, "ArrowRight", 3), 2);
  assert.equal(nextIndex(0, "ArrowLeft", 3), 0);
  assert.equal(nextIndex(1, "End", 5), 4);
  assert.equal(nextIndex(3, "Home", 5), 0);
  assert.equal(nextIndex(1, "x", 5), 1);
  assert.equal(nextIndex(0, "ArrowRight", 0), -1);
});
