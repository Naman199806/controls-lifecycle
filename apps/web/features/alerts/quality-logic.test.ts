import assert from "node:assert/strict";
import { test } from "node:test";
import { healthIsQuiet, muteHoursLabel, openFor, perHourLabel, tuneTarget, untilLabel, validateMute, validateSettings, windowLabel } from "./quality-logic";
import type { AlertHealth, LineSettingsBody } from "./quality-types";

const settings = (o: Partial<LineSettingsBody> = {}): LineSettingsBody => ({
  dedupe_window_minutes: 30, chatter_limit_per_hour: 5, manager_escalate_minutes: 60, utc_offset_minutes: 0, thresholds: {}, quiet_windows: [], ...o });

test("a mute needs a reason and a sensible length", () => {
  assert.equal(validateMute({ reason: "Sensor swap in progress", hours: 2 }), null);
  assert.match(validateMute({ reason: "  ", hours: 2 }) ?? "", /why/);
  assert.match(validateMute({ reason: "ok ok", hours: 0 }) ?? "", /1 hour to 30 days/);
  assert.match(validateMute({ reason: "ok ok", hours: 24 * 31 }) ?? "", /30 days/);
});

test("line settings are checked before they are sent", () => {
  assert.equal(validateSettings(settings()), null);
  assert.match(validateSettings(settings({ dedupe_window_minutes: 0 })) ?? "", /Group repeats/);
  assert.match(validateSettings(settings({ chatter_limit_per_hour: 0 })) ?? "", /Chattering/);
  assert.match(validateSettings(settings({ thresholds: { line_down: -1 } })) ?? "", /Line down/);
  assert.match(validateSettings(settings({ quiet_windows: [{ shift: " ", start: "22:00", end: "06:00" }] })) ?? "", /Name each/);
  assert.match(validateSettings(settings({ quiet_windows: [{ shift: "Night", start: "25:00", end: "06:00" }] })) ?? "", /HH:MM/);
  assert.equal(validateSettings(settings({ quiet_windows: [{ shift: "Night", start: "22:00", end: "06:00" }] })), null);
});

test("a quiet window across midnight says so", () => {
  assert.equal(windowLabel({ shift: "Night", start: "22:00", end: "06:00" }), "Night: 22:00 to 06:00 (past midnight)");
  assert.equal(windowLabel({ shift: "Lunch", start: "12:00", end: "12:30" }), "Lunch: 12:00 to 12:30");
});

test("wording", () => {
  assert.equal(perHourLabel(0.25), "0.3 per hour");
  assert.equal(perHourLabel(12.4), "12 per hour");
  assert.equal(openFor(30), "30 h");
  assert.equal(openFor(72), "3 days");
  assert.equal(muteHoursLabel(1), "1 hour");
  assert.equal(muteHoursLabel(24), "1 day");
  assert.equal(muteHoursLabel(72), "3 days");
  assert.equal(untilLabel("2026-12-08T16:00:00Z"), "2026-12-08 16:00 UTC");
});

test("the tune link brings you back to the right rule, and ignores junk", () => {
  const q = (s: string) => new URLSearchParams(s);
  assert.deepEqual(tuneTarget(q("kind=line_down&line=abc")), { kind: "line_down", line: "abc" });
  assert.deepEqual(tuneTarget(q("kind=coffee")), { kind: null, line: null });
});

test("an empty health report is quiet", () => {
  const h: AlertHealth = { window_hours: 24, target_per_hour: 6, people: [], noisiest: [], chattering: [], standing: [], muted: [], source: "s" };
  assert.equal(healthIsQuiet(h), true);
  assert.equal(healthIsQuiet({ ...h, standing: [{ id: "1", kind: "line_down", label: "Line down", line_id: "l", line_name: "F", recipient: "O", open_hours: 30, tune_link: "/x" }] }), false);
});
