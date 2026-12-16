import { test } from "node:test";
import assert from "node:assert/strict";
import { definitionOf } from "./definitions";
import { NO_DATA, formatMetric, fromRatio, minutesText, pointsText, ratioText, signedMetric } from "./format";

test("percent: one decimal below 10, whole above", () => {
  assert.equal(formatMetric(9.44, "%"), "9.4%");
  assert.equal(formatMetric(0, "%"), "0.0%");
  assert.equal(formatMetric(9.96, "%"), "10%");
  assert.equal(formatMetric(70.6, "%"), "71%");
  assert.equal(formatMetric(100, "%"), "100%");
  assert.equal(ratioText(0.095), "9.5%");
  assert.equal(fromRatio(0.706), 70.6);
  assert.equal(fromRatio(null), null);
});

test("minutes and counts are whole; money is dollars", () => {
  assert.equal(minutesText(1234.6), "1,235 min");
  assert.equal(minutesText(144), "144 min");
  assert.equal(formatMetric(1, "stops"), "1 stop");
  assert.equal(formatMetric(3.5, "stops"), "3.5 stops");
  assert.equal(formatMetric(3, "minutes"), "3 min");
  assert.equal(formatMetric(7400.4, "cost"), "$7,400");
  assert.equal(formatMetric(4.5, "$/min"), "$4.50/min");
  assert.equal(formatMetric(45.2, "$/min"), "$45/min");
  assert.equal(formatMetric(1.333, ""), "1.33");
});

test("no value says so, never zero or a dash", () => {
  for (const unit of ["%", "min", "cost", ""]) assert.equal(formatMetric(null, unit), NO_DATA);
  assert.equal(formatMetric(Number.NaN, "min"), NO_DATA);
});

test("changes carry a sign, and none when nothing moved", () => {
  assert.equal(signedMetric(64, "min"), "+64 min");
  assert.equal(signedMetric(-5, "min"), "−5 min");
  assert.equal(signedMetric(0.2, "min"), "0 min");
  assert.equal(pointsText(-3), "−3.0 pts");
  assert.equal(pointsText(12.4), "+12 pts");
});

test("definitions come from the KPI library, with the rules' own names", () => {
  assert.equal(definitionOf("oee").unit, "%");
  assert.equal(definitionOf("quality").name, definitionOf("quality_rate").name);
  assert.equal(definitionOf("mttr_minutes").unit, "min");
  assert.equal(definitionOf("downtime_minutes").direction, "down");
  assert.equal(definitionOf("cost_of_downtime").unit, "cost");
});
