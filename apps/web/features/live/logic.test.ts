import { test } from "node:test";
import assert from "node:assert/strict";
import {
  STATE_STYLE, formatDuration, formatPct, formatValue, lastSeenText, liveDuration, sortMachines, sparkline, trendWord,
} from "./logic";
import { simulateLine } from "./mock";
import type { LiveMachine, LiveState } from "./types";

const machine = (name: string, state: LiveState, extra: Partial<LiveMachine> = {}): LiveMachine => ({
  id: name, name, href: `/machines/${name}`, state, state_label: STATE_STYLE[state].label, since: null,
  duration_seconds: null, reason_code: null, reason_text: null, source: null, last_seen: null, stale: false,
  running_pct_today: null, downtime_minutes_today: null, stops_today: 0, parameters: [], ...extra,
});

test("every state has text and a glyph, not colour alone", () => {
  for (const s of Object.values(STATE_STYLE)) {
    assert.ok(s.label.length > 0 && s.glyph.length > 0);
  }
  assert.equal(new Set(Object.values(STATE_STYLE).map((s) => s.glyph)).size, 5);
});

test("problems sort first", () => {
  const out = sortMachines([machine("B", "running"), machine("A", "unknown"), machine("C", "stopped"),
    machine("D", "faulted"), machine("E", "idle")]);
  assert.deepEqual(out.map((m) => m.state), ["faulted", "stopped", "idle", "running", "unknown"]);
});

test("durations read naturally", () => {
  assert.equal(formatDuration(null), "—");
  assert.equal(formatDuration(42), "42 s");
  assert.equal(formatDuration(15 * 60), "15 min");
  assert.equal(formatDuration(2 * 3600), "2 h");
  assert.equal(formatDuration(2 * 3600 + 5 * 60), "2 h 5 min");
  assert.equal(formatDuration(3 * 86400 + 3600), "3 d 1 h");
});

test("numbers and percents", () => {
  assert.equal(formatPct(0.9375), "93.8%");
  assert.equal(formatPct(null), "—");
  assert.equal(formatValue(21.5, "°C"), "21.5 °C");
  assert.equal(formatValue(240.04, "bpm"), "240.0 bpm");
  assert.equal(formatValue(2, null), "2");
  assert.equal(formatValue(null, "bar"), "—");
});

test("duration keeps counting between polls, capped at one minute of drift", () => {
  const m = machine("A", "stopped", { duration_seconds: 100 });
  const asOf = "2026-12-07T12:00:00Z";
  assert.equal(liveDuration(m, asOf, Date.parse(asOf) + 5000), 105);
  assert.equal(liveDuration(m, asOf, Date.parse(asOf) + 600_000), 160);
  assert.equal(liveDuration(machine("B", "unknown"), asOf, Date.parse(asOf)), null);
});

test("last seen text", () => {
  assert.equal(lastSeenText(null, "2026-12-07T12:00:00Z"), "No data received yet");
  assert.equal(lastSeenText("2026-12-07T11:59:50Z", "2026-12-07T12:00:00Z"), "Last data just now");
  assert.equal(lastSeenText("2026-12-07T11:48:00Z", "2026-12-07T12:00:00Z"), "Last data 12 min ago");
});

test("sparkline scales into the box and handles flat and single values", () => {
  const pts = [0, 5, 10].map((v, i) => ({ ts: `2026-12-07T12:00:0${i}Z`, value: v }));
  assert.equal(sparkline(pts, 100, 20), "2.0,18.0 50.0,10.0 98.0,2.0");
  assert.equal(sparkline([{ ts: "x", value: 3 }, { ts: "y", value: 3 }], 100, 20), "2.0,10.0 98.0,10.0");
  assert.equal(sparkline([{ ts: "x", value: 3 }], 100, 20), "50.0,10.0");
  assert.equal(sparkline([], 100, 20), "");
  assert.equal(trendWord(pts), "rising");
  assert.equal(trendWord([...pts].reverse()), "falling");
  assert.equal(trendWord([{ ts: "x", value: 1 }]), null);
});

test("simulated line moves with time and stays consistent", () => {
  const dayStart = "2026-12-07T00:00:00.000Z";
  const t = Date.parse("2026-12-07T10:07:30Z");   // minute 7 of the cycle: capper faulted
  const a = simulateLine("l1", "Bottling line 1", t, dayStart);
  const byName = Object.fromEntries(a.machines.map((m) => [m.name, m]));
  assert.equal(byName["Capper"].state, "faulted");
  assert.equal(byName["Capper"].reason_text, "Servo drive overload");
  assert.equal(byName["Capper"].since, "2026-12-07T10:05:00.000Z");
  assert.equal(byName["Case packer"].state, "unknown");
  assert.equal(byName["Filler"].parameters[0].values.length, 30);
  const total = Object.values(a.counts).reduce((x, y) => x + y, 0);
  assert.equal(total, a.machines.length);
  for (const m of a.machines) {
    if (m.running_pct_today != null) assert.ok(m.running_pct_today >= 0 && m.running_pct_today <= 1);
  }
  const b = simulateLine("l1", "Bottling line 1", Date.parse("2026-12-07T10:12:00Z"), dayStart);
  assert.equal(b.machines.find((m) => m.name === "Filler")!.state, "stopped");
  assert.equal(b.machines.find((m) => m.name === "Labeler")!.state, "idle");
  assert.equal(a.machines.find((m) => m.name === "Filler")!.stops_today, 13);   // jams start at minute 25, 70, ... 565
});

test("simulation animates the line's own machines when given", () => {
  const out = simulateLine("line-a1", "Filler line 1", Date.parse("2026-12-07T10:07:30Z"), "2026-12-07T00:00:00.000Z",
    [{ id: "m1", name: "Filler PLC cell" }, { id: "m2", name: "Cap press" }, { id: "m3", name: "Robot" }, { id: "m4", name: "Wrapper" }, { id: "m5", name: "Extra" }]);
  assert.deepEqual(out.machines.map((m) => [m.name, m.state, m.href]), [
    ["Filler PLC cell", "running", "/machines/m1"], ["Cap press", "faulted", "/machines/m2"], ["Robot", "running", "/machines/m3"],
    ["Wrapper", "unknown", "/machines/m4"], ["Extra", "unknown", "/machines/m5"]]);
});
