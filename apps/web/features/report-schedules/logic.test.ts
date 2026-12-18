import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { formatMetric } from "../metric-source/format";
import { canRetry, cellText, channelWarning, isTime, shown, timeZones, toSubscription, whenText } from "./logic";
import type { PackCell, PackInfo } from "./types";

const weekly = { key: "line_owner_weekly", cadence: "weekly" } as PackInfo;
const monthly = { key: "plant_monthly", cadence: "monthly" } as PackInfo;

/** The server's python formatter and this one must write every number the same way: one golden file, read by both. */
test("the web formatter matches the golden strings the server's pack formatter is tested against", () => {
  const golden = JSON.parse(readFileSync(fileURLToPath(new URL("../../../../packages/reports/tests/fixtures/metric_format.json", import.meta.url)), "utf8"));
  assert.ok(golden.cases.length > 15);
  for (const [value, unit, expected] of golden.cases) assert.equal(formatMetric(value, unit), expected, `${value} ${unit}`);
});

test("when a pack arrives, in words", () => {
  assert.equal(whenText(weekly, { weekday: 0, month_day: null, time: "07:00", tz: "Europe/Berlin" }), "Every Monday at 07:00 (Europe/Berlin)");
  assert.equal(whenText(monthly, { weekday: null, month_day: 2, time: "08:30", tz: "UTC" }), "Day 2 of each month at 08:30 (UTC)");
});

test("a weekly pack sends a weekday, a monthly one a day of the month", () => {
  const v = { channel: "slack", weekday: "3", month_day: "5", time: "06:30", tz: "UTC" };
  assert.deepEqual(toSubscription(weekly, v), { pack_key: "line_owner_weekly", channel: "slack", time: "06:30", tz: "UTC", weekday: 3 });
  assert.deepEqual(toSubscription(monthly, v), { pack_key: "plant_monthly", channel: "slack", time: "06:30", tz: "UTC", month_day: 5 });
});

test("times are 24 hour HH:MM", () => {
  for (const ok of ["00:00", "07:05", "23:59"]) assert.ok(isTime(ok), ok);
  for (const bad of ["7:00", "24:00", "07:60", "", "07:00 am"]) assert.ok(!isTime(bad), bad);
});

test("the time zone list always holds the current zone", () => {
  assert.ok(timeZones("Pacific/Auckland").includes("Pacific/Auckland"));
  assert.ok(timeZones("UTC").length > 3);
});

test("a figure reads the same in the page and in the message", () => {
  const c: PackCell = { label: "OEE", kpi: "oee", value: 70.6, unit: "%", display: "71%", status: "live", goal: 85, goal_display: "85%" };
  assert.equal(shown(c), c.display);
  assert.equal(cellText(c), "OEE: 71% (goal 85%)");
  assert.equal(cellText({ ...c, value: null, display: "No data yet", goal: null, goal_display: null, status: "no_data" }), "OEE: No data yet");
  assert.equal(cellText({ ...c, status: "partial" }), "OEE: 71% (goal 85%) [partial data]");
});

test("only a failed send can be retried; chat channels warn that a channel is shared", () => {
  assert.ok(canRetry({ status: "failed" }) && !canRetry({ status: "sent" }) && !canRetry({ status: "pending" }));
  assert.equal(channelWarning("email"), null);
  assert.match(channelWarning("teams") ?? "", /everyone in that channel/);
});
