import assert from "node:assert/strict";
import { test } from "node:test";
import { kpiLiveTranslator } from "../../lib/i18n/kpilive-catalog";
import { reasonText, verdict } from "./adds-up-logic";
import type { AddsUp } from "./live-types";

const got: AddsUp = {
  machine_id: "m", machine_name: "Filler", start: "2026-12-01T06:00:00Z", end: "2026-12-01T14:00:00Z", time_zone: "UTC",
  status: "explained", cannot_say: null, parts: 48, parts_not_read: 0, parts_not_read_at_least: false, difference: -950, reasons: [],
  counter_start: { at: "2026-12-01T06:00:00Z", value: 980 }, counter_end: { at: "2026-12-01T14:00:00Z", value: 30 },
};

test("the answer names both numbers, in both languages, and leaves no unfilled word", () => {
  for (const locale of ["en", "es"] as const) {
    const t = kpiLiveTranslator(locale);
    for (const status of ["adds_up", "explained", "differs"] as const) {
      assert.match(verdict(t, { ...got, status }), /48/);
    }
    for (const cannot_say of ["no_counter", "no_reading", "readings_removed", "two_counters"] as const) {
      assert.doesNotMatch(verdict(t, { ...got, status: "cannot_say", cannot_say }), /kpilive\.|\{/);
    }
    for (const kind of ["reset", "not_read", "first_reading_late", "hours_differ"] as const) {
      const text = reasonText(t, { kind, start: got.start, end: got.end, before: 998, after: 4, parts: 998 }, () => "06:00");
      assert.doesNotMatch(text, /kpilive\.|\{/);
      assert.match(text, /\+998/);
    }
  }
});
