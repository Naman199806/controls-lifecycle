import assert from "node:assert/strict";
import { test } from "node:test";
import { contextShort, grouped, periodOptions } from "./logic";

test("periods are the last six quarters and two years", () => {
  const keys = periodOptions(new Date("2026-02-10T00:00:00Z")).map((p) => p.key);
  assert.deepEqual(keys, ["2026-Q1", "2025-Q4", "2025-Q3", "2025-Q2", "2025-Q1", "2024-Q4", "2026", "2025"]);
});

test("numbers are grouped in a fixed order and empty groups are dropped", () => {
  const m = (key: string, group: string) => ({ key, group, label: key, value: 1, display: "1", sentence: "", context: "", sources: [] });
  assert.deepEqual(grouped([m("b", "work"), m("a", "wins")]).map((g) => g.key), ["wins", "work"]);
});

test("context says workload and the line against the plant", () => {
  const got = contextShort({
    workload: { open_items: 3, open_tickets: 3, open_projects: 0, open_goals: 0, lines_owned: 1, sentence: "" },
    lines: [{ id: "l", name: "Filler 1", href: "/lines/l", trust: "ok", baseline_oee: 0.52, plant_oee: null, stop_rate: null, plant_stop_rate: null, window: "", sentence: "" }],
  });
  assert.equal(got, "3 open, 1 line owned · Filler 1 OEE 52% vs plant No data yet");
});
