import { test } from "node:test";
import assert from "node:assert/strict";
import { changeLabel, changeTone, dayLabel, formatValue, percentChange, severityLabel, sourceLabel, windowLabel } from "./logic";
import { mockFocus, mockFocusHome, setMockFocus } from "./mock";
import type { FocusNumber } from "./types";

const num = (p: Partial<FocusNumber>): FocusNumber => ({
  key: "downtime_minutes", label: "Downtime this week", unit: "minutes", this_week: 212, baseline_week: 386.4, change: -174.4, better: true, ...p,
});

test("values", () => {
  assert.equal(formatValue(212, "minutes"), "212 min");
  assert.equal(formatValue(1234.56, "minutes"), "1,234.6 min");
  assert.equal(formatValue(1, "stops"), "1 stop");
  assert.equal(formatValue(3.5, "stops"), "3.5 stops");
  assert.equal(formatValue(null, "minutes"), "—");
  assert.equal(formatValue(Number.NaN, "minutes"), "—");
});

test("change against the baseline week: lower is better", () => {
  assert.equal(changeLabel(num({})), "174.4 min less than the baseline week");
  assert.equal(changeLabel(num({ unit: "stops", change: 1, better: false })), "1 stop more than the baseline week");
  assert.equal(changeLabel(num({ change: 0, better: null })), "Same as the baseline week");
  assert.equal(changeLabel(num({ baseline_week: null, change: null, better: null })), "No baseline to compare yet");
  assert.equal(changeTone(num({})), "success");
  assert.equal(changeTone(num({ better: false })), "danger");
  assert.equal(changeTone(num({ better: null })), "neutral");
  assert.equal(percentChange(num({})), -45);
  assert.equal(percentChange(num({ baseline_week: 0 })), null);
});

test("where the setting came from", () => {
  assert.equal(sourceLabel({ enabled: true, source: "pilot", pilot_line_name: "Filler line 1" }), "On because your company is in a pilot on Filler line 1");
  assert.equal(sourceLabel({ enabled: false, source: "admin", pilot_line_name: null }), "Off, chosen by an owner or admin");
  assert.equal(sourceLabel({ enabled: false, source: "default", pilot_line_name: null }), "Off: your company has no pilot running");
});

test("labels", () => {
  assert.equal(severityLabel(1), "Line down");
  assert.equal(severityLabel(9), "Severity 9");
  assert.equal(dayLabel("2026-12-03"), "Dec 3");
  assert.equal(dayLabel("2026-12-09T23:30:00Z"), "Dec 9");
  assert.equal(windowLabel({ since: "2026-12-03", until: "2026-12-09" }), "Dec 3 – Dec 9");
});

test("offline sample: on by default in the demo pilot, an admin can turn it off and back to the default", () => {
  // The demo starts with focus off (full product and persona sidebars); Settings turns it on.
  assert.deepEqual([mockFocus().enabled, mockFocus().source], [false, "admin"]);
  assert.deepEqual([setMockFocus(true).enabled, mockFocus().source], [true, "admin"]);
  assert.deepEqual([setMockFocus(null).enabled, mockFocus().source], [false, "admin"]);
  const home = mockFocusHome("line-a1");
  assert.deepEqual(home.numbers.map((n) => n.key), ["downtime_minutes", "mttr_minutes", "repeat_stops"]);
  assert.ok(home.fix_first.every((f, i, a) => i === 0 || a[i - 1].downtime_minutes >= f.downtime_minutes));
  assert.equal(mockFocusHome("other").notes.length, 1);
});
