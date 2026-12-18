import { describe, it } from "node:test";
import assert from "node:assert/strict";
import { settingsErrors, settingsOrder } from "./settings-errors";
import type { LineSettingsBody } from "./quality-types";

const ok: LineSettingsBody = { dedupe_window_minutes: 30, chatter_limit_per_hour: 6, manager_escalate_minutes: 60, utc_offset_minutes: 0, thresholds: {}, quiet_windows: [] };

describe("line settings errors", () => {
  it("has none for good settings", () => assert.deepEqual(settingsErrors(ok), {}));
  it("gives one message per field, keyed by the field", () => {
    const e = settingsErrors({ ...ok, dedupe_window_minutes: 0, chatter_limit_per_hour: 601, manager_escalate_minutes: Number.NaN });
    assert.deepEqual(Object.keys(e).sort(), ["chatter", "dedupe", "escalate"]);
    assert.equal(e.dedupe, "Group repeats within 1 to 1440 minutes.");
  });
  it("names a threshold and a quiet window that are wrong", () => {
    const e = settingsErrors({ ...ok, thresholds: { line_down: -1 }, quiet_windows: [{ shift: " ", start: "22:00", end: "06:00" }, { shift: "Night", start: "25:00", end: "06:00" }] });
    assert.match(e["threshold-line_down"], /Line down: use a number from 0 to 100000/);
    assert.equal(e["window-0"], "Name this quiet window by its shift.");
    assert.equal(e["window-1"], "Night: give both times as HH:MM, 24 hour.");
  });
  it("lists fields in page order", () => {
    assert.deepEqual(settingsOrder({ ...ok, quiet_windows: [{ shift: "A", start: "01:00", end: "02:00" }] }).slice(-4), ["window-0", "dedupe", "chatter", "escalate"]);
  });
});
