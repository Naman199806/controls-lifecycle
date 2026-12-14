import assert from "node:assert/strict";
import { test } from "node:test";
import type { BrowseResult, Health, MapItem } from "../connections/types";
import {
  groupTags, healthLines, lineChecklist, machineChecklist, mapBody, mappingProblems, picksFromMap, previewRows,
  previewSummary, sampleBrowse, sampleValue, suggestPicks, testResult,
} from "./logic";

const M = [{ id: "m1", name: "Filler" }, { id: "m2", name: "Capper" }];
const item = (machine_id: string, role: MapItem["role"], params: Record<string, unknown> = {}): MapItem =>
  ({ address: `${machine_id}.${role}`, machine_id, role, params });

test("mapping needs at least one tag", () => {
  assert.deepEqual(mappingProblems({ picks: {}, ideal: {}, machines: M }), ["Pick at least one tag."]);
});

test("good count needs an ideal cycle time in seconds", () => {
  const p = mappingProblems({ picks: { m1: { good: "a" } }, ideal: {}, machines: M });
  assert.equal(p.length, 1);
  assert.match(p[0], /Filler: enter the ideal cycle time/);
  assert.deepEqual(mappingProblems({ picks: { m1: { good: "a" } }, ideal: { m1: "0.4" }, machines: M }), []);
  assert.equal(mappingProblems({ picks: { m1: { good: "a" } }, ideal: { m1: "0" }, machines: M }).length, 1);
});

test("one tag cannot feed two slots", () => {
  const p = mappingProblems({ picks: { m1: { state: "x" }, m2: { state: "x" } }, ideal: {}, machines: M });
  assert.equal(p.length, 1);
  assert.match(p[0], /Capper: State uses a tag that Filler state already uses/);
});

test("map round trip keeps the ideal rate and leaves speed signals alone", () => {
  const saved = [item("m1", "run_state"), item("m1", "good_count", { ideal_cycle_seconds: 0.4 }), item("m1", "speed")];
  const { picks, ideal } = picksFromMap(saved);
  assert.deepEqual(picks, { m1: { state: "m1.run_state", good: "m1.good_count" } });
  assert.deepEqual(ideal, { m1: "0.4" });
  const body = mapBody(picks, ideal, saved);
  assert.equal(body.items.length, 3);
  assert.deepEqual(body.items.find((i) => i.role === "good_count")?.params, { ideal_cycle_seconds: 0.4 });
  assert.ok(body.items.some((i) => i.role === "speed"));
});

test("suggestions fill only empty slots", () => {
  const b: BrowseResult = { items: [], machines: M, suggestions: [
    { address: "s1", name: "Filler/State", role: "run_state", machine_id: "m1", machine_name: "Filler", why: "", confirmed: false },
    { address: "s2", name: "Filler/Good", role: "good_count", machine_id: "m1", machine_name: "Filler", why: "", confirmed: false },
    { address: "s3", name: "x", role: "speed", machine_id: "m1", machine_name: "Filler", why: "", confirmed: false },
  ] };
  assert.deepEqual(suggestPicks(b, { m1: { state: "mine" } }), { m1: { state: "mine", good: "s2" } });
});

test("checklist rules, in the brief's words", () => {
  const only = machineChecklist([item("m1", "run_state"), item("m1", "good_count", { ideal_cycle_seconds: 0 })]);
  const t = Object.fromEntries(only.map((i) => [i.key, i.text]));
  assert.equal(t.availability, "Availability: ready.");
  assert.equal(t.performance, "Performance: needs ideal rate.");
  assert.equal(t.quality, "Quality: needs reject count.");
  assert.equal(t.downtime_reasons, "Stop reasons: needs a stop reason tag.");
  const all = machineChecklist([item("m1", "run_state"), item("m1", "good_count", { ideal_cycle_seconds: 0.4 }),
    item("m1", "reject_count"), item("m1", "fault_code")]);
  assert.ok(all.every((i) => i.state === "ready"));
  assert.ok(machineChecklist([]).every((i) => i.state === "needs"));
});

test("the line is ready for a KPI only when every machine is", () => {
  const items = [item("m1", "run_state"), item("m2", "good_count", { ideal_cycle_seconds: 1 })];
  const c = lineChecklist(M, items);
  const by = Object.fromEntries(c.summary.map((s) => [s.key, s]));
  assert.equal(by.availability.state, "needs");
  assert.match(by.availability.text, /on Capper/);
  assert.match(by.performance.text, /on Filler/);
  assert.equal(c.allReady, false);
  assert.equal(lineChecklist([], []).summary[0].text, "Add a machine to the line first.");
  const ok = lineChecklist([M[0]], [item("m1", "run_state")]);
  assert.equal(ok.summary[0].state, "ready");
});

test("test button words", () => {
  assert.deepEqual(testResult({ status: "tested", browsed: 1, last_seen: null }), { ok: true, text: "Connected read-only. Found 1 tag." });
  assert.equal(testResult({ status: "draft", browsed: 0, last_seen: "2026-01-01T00:00:00Z" }).ok, false);
  assert.match(testResult({ status: "draft", browsed: 0, last_seen: null }).text, /No answer from the collector/);
});

test("tag search groups by folder and filters by name", () => {
  const g = groupTags([{ address: "a", name: "Filler/State" }, { address: "b", name: "Filler/Good" }, { address: "c", name: "Capper/State" }], "state");
  assert.deepEqual(g.map((x) => x.folder), ["Filler", "Capper"]);
  assert.equal(g[0].tags[0].label, "State");
  assert.deepEqual(groupTags([{ address: "z", name: null }], "").map((x) => x.folder), ["Tags"]);
});

test("preview rows: live, quiet, waiting", () => {
  const now = Date.parse("2026-01-01T00:01:00Z");
  const rows = previewRows(["a", "b", "c"], [
    { address: "a", value: "1", seen: "2026-01-01T00:00:58Z" },
    { address: "b", value: "5", seen: "2026-01-01T00:00:10Z" },
  ], now);
  assert.deepEqual(rows.map((r) => r.state), ["live", "quiet", "waiting"]);
  assert.equal(previewSummary(rows), "2 of 3 tags gave a value. 1 still waiting.");
  assert.equal(previewSummary(rows.slice(0, 2)), "All 2 tags gave a value.");
});

test("health: a mapped tag that stops updating is a warning", () => {
  const h: Health = { status: "degraded", collector: "up", last_seen: null, stale: ["x"], gaps: [{ address: "x", start: "", end: "", minutes: 12.4 }],
    clock_drift_seconds: 0, buffered: 0, warnings: [], alert: null, signals: [
      { address: "x", role: "good_count", machine_name: "Filler", last_value: "5", last_seen: "2026-01-01T00:00:00Z", stale: true },
      { address: "y", role: "run_state", machine_name: "Filler", last_value: "1", last_seen: "2026-01-01T00:09:00Z", stale: false },
    ] };
  const l = healthLines(h, Date.parse("2026-01-01T00:10:00Z"));
  assert.equal(l[0].text, "Filler · good count stopped updating, last value 10 min ago.");
  assert.equal(l[1].text, "Gap of 12 min in x.");
  const ok = healthLines({ ...h, status: "ok", stale: [], gaps: [], signals: [] });
  assert.deepEqual(ok, [{ tone: "success", text: "Every mapped tag is updating." }]);
  assert.equal(healthLines({ ...h, status: "down", alert: "Connection down: KepServer", signals: [], gaps: [] })[0].tone, "danger");
});

test("sample mode: tags per machine and deterministic values", () => {
  const b = sampleBrowse(M);
  assert.equal(new Set(b.items.map((i) => i.address)).size, b.items.length);
  assert.equal(b.suggestions.filter((s) => s.machine_id === "m2").length, 4);
  assert.equal(sampleValue("ns=2;s=Filler.GoodCount", 10), sampleValue("ns=2;s=Filler.GoodCount", 10));
  assert.notEqual(sampleValue("ns=2;s=Filler.GoodCount", 10), sampleValue("ns=2;s=Filler.GoodCount", 11));
});
