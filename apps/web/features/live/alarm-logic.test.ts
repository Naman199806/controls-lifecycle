import { test } from "node:test";
import assert from "node:assert/strict";
import { BAND_STYLE, decide, floodText, formatRate, orderSuggestions, sharePct, standingText, suggestionLine, topSummary } from "./alarm-logic";
import { simulateAlarms } from "./alarm-mock";
import type { StopSuggestion } from "./alarm-types";

const sug = (id: string, state: StopSuggestion["state"], at: string, reason: string | null = null): StopSuggestion => ({
  stop_id: id, machine_name: "Filler", stop_started_at: at, alarm_text: "Jam", alarm_raised_at: at, suggested_reason: reason, state,
});

test("every band has words and a glyph, not colour alone", () => {
  for (const b of Object.values(BAND_STYLE)) assert.ok(b.label && b.glyph && b.note);
  assert.equal(new Set(Object.values(BAND_STYLE).map((b) => b.glyph)).size, 4);
});

test("numbers read naturally", () => {
  assert.equal(formatRate(7.84), "7.8/h");
  assert.equal(formatRate(24.4), "24/h");
  assert.equal(formatRate(NaN), "—");
  assert.equal(sharePct(0.2184), "22%");
  assert.equal(sharePct(0.004), "<1%");
  assert.equal(sharePct(0), "0%");
  assert.equal(standingText(31), "31 h");
  assert.equal(standingText(72), "3 days");
  assert.equal(floodText(0, 0), "None");
  assert.equal(floodText(1, 18), "1 flood, 18 min");
  assert.equal(floodText(2, 40.4), "2 floods, 40 min");
});

test("a suggestion shows the alarm text first and says when nothing is learned", () => {
  assert.equal(suggestionLine(sug("a", "pending", "2026-12-01T06:00:00Z", "Product jam")), "Jam → suggested reason: Product jam");
  assert.match(suggestionLine(sug("a", "pending", "2026-12-01T06:00:00Z")), /no reason learned/);
});

test("undecided suggestions sort first, newest first; deciding is once", () => {
  const list = [sug("old", "pending", "2026-12-01T05:00:00Z"), sug("done", "confirmed", "2026-12-01T09:00:00Z"),
    sug("new", "pending", "2026-12-01T07:00:00Z")];
  assert.deepEqual(orderSuggestions(list).map((s) => s.stop_id), ["new", "old", "done"]);
  const after = decide(list, "old", "dismissed");
  assert.equal(after.find((s) => s.stop_id === "old")?.state, "dismissed");
  assert.equal(decide(after, "done", "dismissed").find((s) => s.stop_id === "done")?.state, "confirmed");
  assert.equal(list[0].state, "pending");           // input untouched
});

test("top summary and the simulation", () => {
  assert.equal(topSummary([]), null);
  const a = simulateAlarms(Date.parse("2026-12-01T12:00:00Z"), ["Filler", "Capper"]);
  assert.match(topSummary(a.kpis.top) ?? "", /^The top 3 alarms make up \d+% of all alarms\.$/);
  assert.equal(a.suggestions[1].machine_name, "Capper");
  assert.equal(simulateAlarms(0, []).suggestions[0].machine_name, "Filler");
  assert.ok(a.kpis.top.every((r) => r.share > 0 && r.share < 1));
});
