import { test } from "node:test";
import assert from "node:assert/strict";
import type { LiveMachine } from "../live/types";
import { along, bufferFill, fitView, linkPath, machineItems, reveal, scaleBar, screenBox, toScreen, zoomAt } from "./geometry";
import { sampleLayout, sampleMachines, withSampleBuffers } from "./mock";
import { constraintOf, MAP_STATES, statusOf, trackActive } from "./state";

const live = (id: string, over: Partial<LiveMachine> = {}): LiveMachine => ({
  id, name: id, href: `/machines/${id}`, state: "running", state_label: "Running", since: "2026-01-05T06:00:00Z",
  duration_seconds: 60, reason_code: null, reason_text: null, source: "mqtt", last_seen: "2026-01-05T06:01:00Z",
  stale: false, running_pct_today: 1, downtime_minutes_today: 0, stops_today: 0, parameters: [], ...over,
});

test("states: idle splits into starved and blocked by its reason; old or missing data is no data", () => {
  assert.equal(statusOf(undefined).state, "nodata");
  assert.equal(statusOf(live("a", { state: "unknown" })).state, "nodata");
  assert.equal(statusOf(live("a", { stale: true })).state, "nodata");
  assert.equal(statusOf(live("a", { state: "idle", reason_code: "STARVED" })).state, "starved");
  assert.equal(statusOf(live("a", { state: "idle", reason_text: "Blocked downstream" })).state, "blocked");
  assert.equal(statusOf(live("a", { state: "idle", reason_text: "Idle (starved or blocked)" })).state, "idle");
});

test("states: a stop reason only while stopped or faulted, and every state has a word and a glyph", () => {
  assert.equal(statusOf(live("a", { state: "faulted", reason_code: "E1", reason_text: "Overload" })).reason, "Overload");
  assert.equal(statusOf(live("a", { state: "stopped" })).reason, "No reason given");
  assert.equal(statusOf(live("a", { reason_code: "E1" })).reason, null);
  for (const s of Object.values(MAP_STATES)) assert.ok(s.label && s.glyph);
});

test("constraint: the longest active period wins and survives running to faulted; waiting ends it", () => {
  const first = [live("a", { since: "2026-01-05T05:00:00Z" }), live("b", { since: "2026-01-05T06:00:00Z" })];
  const t1 = trackActive(new Map(), first);
  assert.equal(constraintOf(t1, first), "a");
  const faulted = [live("a", { state: "faulted", since: "2026-01-05T07:00:00Z" }), first[1]];
  assert.equal(constraintOf(trackActive(t1, faulted), faulted), "a");
  const waiting = [live("a", { state: "idle", reason_code: "STARVED" }), first[1]];
  assert.equal(constraintOf(trackActive(t1, waiting), waiting), "b");
});

test("constraint: none on a tie or with one machine reporting", () => {
  const tie = [live("a"), live("b")];
  assert.equal(constraintOf(trackActive(new Map(), tie), tie), null);
  const alone = [live("a"), live("b", { stale: true })];
  assert.equal(constraintOf(trackActive(new Map(), alone), alone), null);
});

test("view: fit centres the drawing, zoom keeps the pointed spot still and is limited", () => {
  const fit = fitView({ width_mm: 10000, depth_mm: 5000 }, { width: 1032, height: 632 });
  assert.equal(fit.scale, 0.1);
  assert.deepEqual(toScreen(fit, [0, 0]), [16, 66]);
  const z = zoomAt(fit, fit, 2, 16, 66);
  assert.deepEqual(toScreen(z, [0, 0]), [16, 66]);
  assert.equal(z.scale, 0.2);
  assert.equal(zoomAt(fit, fit, 1e9, 0, 0).scale, fit.scale * 30);
  assert.equal(zoomAt(fit, fit, 1e-9, 0, 0).scale, fit.scale * 0.5);
});

test("view: reveal pans an off-screen box into view and leaves a visible one alone", () => {
  const view = { scale: 1, tx: 0, ty: 0 }, size = { width: 400, height: 300 };
  assert.equal(reveal(view, { x: 100, y: 100, w: 50, h: 50 }, size), view);
  assert.deepEqual(reveal(view, { x: 500, y: -40, w: 50, h: 50 }, size), { scale: 1, tx: -166, ty: 56 });
  assert.deepEqual(screenBox(view, [[0, 0], [10, 10]], 44), { x: -17, y: -17, w: 44, h: 44 });
});

test("scale bar: a round number of metres that fits", () => {
  assert.deepEqual(scaleBar(0.035), { metres: 2, px: 70, label: "2 m" });
  assert.equal(scaleBar(0.5).label, "0.2 m");
});

test("conveyors: direction along the path, from the link or centre to centre", () => {
  assert.deepEqual(along([[0, 0], [10, 0], [10, 10]], 0.75), { at: [10, 5], deg: 90, done: [[0, 0], [10, 0], [10, 5]] });
  const layout = sampleLayout(sampleMachines(2));
  const items = new Map(layout.items.map((i) => [i.id, i]));
  assert.equal(linkPath({ ...layout.links[0], path: [] }, items)!.length, 2);
  assert.equal(linkPath({ ...layout.links[0], path: [], to_item: "gone" }, items), null);
});

test("buffers: filled only from a buffer level, otherwise said to be unknown", () => {
  const level = (value: number, unit: string) => live("a", { parameters: [{ id: "p", name: "Accumulation level", unit, status: "in_control", lsl: null, usl: null, last_value: value, last_ts: null, values: [] }] });
  assert.deepEqual(bufferFill(40, level(10, "units"), undefined), { share: 0.25, text: "Buffer 10 of 40" });
  assert.deepEqual(bufferFill(null, undefined, level(60, "%")), { share: 0.6, text: "Buffer 60%" });
  assert.deepEqual(bufferFill(40, live("a"), live("b")), { share: null, text: "Buffer holds 40, no level data" });
  assert.equal(bufferFill(null, live("a"), undefined), null);
});

test("sample layout: 60 machines in flow order, inside the drawing, built in well under the draw budget", () => {
  const started = performance.now();
  const layout = sampleLayout(sampleMachines(60));
  assert.equal(machineItems(layout).length, 60);
  assert.equal(layout.links.length, 59);
  for (const i of layout.items) for (const [x, y] of i.footprint) assert.ok(x >= 0 && x <= layout.width_mm && y >= 0 && y <= layout.depth_mm, i.id);
  assert.ok(performance.now() - started < 100);
});

test("sample buffers are added only to machines that report", () => {
  const out = withSampleBuffers({ line: { id: "l", name: "L" }, as_of: "x", day_start: "x", refresh_seconds: 10, live_connected: true, running_basis: "",
    counts: { running: 1, stopped: 0, faulted: 0, idle: 0, unknown: 1 }, machines: [live("a"), live("b"), live("c", { stale: true })] }, 0);
  assert.deepEqual(out.machines.map((m) => m.parameters.length), [1, 0, 0]);
});
