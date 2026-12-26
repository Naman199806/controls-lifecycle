/** Brief 341: what may move in the 3D view, and why not when it may not. Synthetic readings only. */
import { test } from "node:test";
import assert from "node:assert/strict";
import { sampleLayout, sampleMachines } from "../line-map/mock";
import type { LiveMachine } from "../live/types";
import type { Replay } from "../map-overlays/types";
import {
  advance, beltsOf, flowOf, itemsOn, MAX_ITEMS, nextStop, perItem, rateAt, spacingFor, spreadOf, whyWords,
  type MotionMachine,
} from "./motion";

const T = Date.parse("2026-03-10T06:00:00Z");
const iso = (s: number) => new Date(T + s * 1000).toISOString();
const machine = (over: Partial<MotionMachine> = {}): MotionMachine => ({
  id: "m1", name: "Filler", counter: true, last_count_at: iso(600), silent: null, silent_since: null, running: null,
  old_after_seconds: 150, steps: [{ start: iso(0), end: iso(600), per_min: 98 }], levels: [], ...over,
});
const live = (state: LiveMachine["state"], reason: string | null = null, stale = false): LiveMachine => ({
  id: "m1", name: "Filler", href: "", state, state_label: state, since: iso(0), duration_seconds: 1, reason_code: null,
  reason_text: reason, source: null, last_seen: iso(600), stale, running_pct_today: null, downtime_minutes_today: null,
  stops_today: 0, parameters: [],
});

test("the rate is the measured one, inside the readings and for a short while after the newest", () => {
  assert.deepEqual(rateAt(machine(), T + 300_000, live("running")), { perMin: 98 });
  assert.deepEqual(rateAt(machine(), T + 700_000, live("running")), { perMin: 98 });
});

test("no reading, an old one, a quiet collector or an unmeasured stretch: no rate, and the reason says which", () => {
  const why = (m: MotionMachine | undefined, t: number, l?: LiveMachine) => rateAt(m, t, l).why;
  assert.equal(why(undefined, T), "no_counter");
  assert.equal(why(machine({ counter: false }), T), "no_counter");
  assert.equal(why(machine({ steps: [] , last_count_at: null }), T), "no_reading");
  assert.equal(why(machine(), T - 1000), "no_reading");
  assert.equal(why(machine(), T + 751_000, live("running")), "old");
  assert.equal(why(machine({ steps: [], last_count_at: iso(0) }), T + 900_000), "old");
  assert.equal(why(machine({ silent: "quiet", silent_since: iso(400) }), T + 300_000, live("running")), "quiet");
  assert.equal(why(machine({ silent: "down" }), T + 300_000), "down");
  assert.equal(why(machine({ steps: [{ start: iso(0), end: iso(600), per_min: null }] }), T + 300_000), "unmeasured");
});

test("a machine that is not running stands, whatever its counter said last", () => {
  for (const state of ["stopped", "faulted", "idle"] as const) {
    assert.equal(rateAt(machine(), T + 300_000, live(state)).why, "stopped");
  }
  assert.equal(rateAt(machine({ running: false }), T + 300_000).why, "stopped");
  assert.equal(rateAt(machine({ steps: [{ start: iso(0), end: iso(600), per_min: 0 }] }), T + 300_000).why, "no_parts");
  // no live state at all is not a stop: the counter is a real reading
  assert.deepEqual(rateAt(machine(), T + 300_000, live("unknown")), { perMin: 98 });
});

test("the words name the machine's missing signal", () => {
  const at = (ms: number) => new Date(ms).toISOString().slice(11, 16);
  assert.match(whyWords({ perMin: null, why: "no_counter" }, at), /no good-part counter mapped/i);
  assert.equal(whyWords({ perMin: null, why: "old", since: T }, at), "no count since 06:00");
  assert.equal(whyWords({ perMin: null, why: "quiet", since: T }, at), "connected, no new values since 06:00");
});

test("belts: each product link knows which machine feeds it, through conveyors, and which one takes from it", () => {
  const layout = sampleLayout(sampleMachines(3));
  const belts = beltsOf(layout);
  assert.deepEqual(belts.map((b) => [b.from, b.to]), [["sample-1", "sample-2"], ["sample-2", "sample-3"]]);
  const [a, b] = layout.links;
  const through = {
    ...layout,
    links: [{ ...a, to_item: "conveyor-0", path: a.path }, { ...b, id: "x", from_item: "conveyor-0", to_item: a.to_item, path: b.path }],
  };
  assert.deepEqual(beltsOf(through).map((x) => [x.from, x.to]), [["sample-1", "sample-2"], ["sample-1", "sample-2"]]);
  assert.equal(beltsOf({ ...layout, links: [{ ...a, kind: "scrap" }] }).length, 0);
});

test("a belt moves, stands, is empty or is unknown, only as the signals say", () => {
  const layout = sampleLayout(sampleMachines(2));
  const belts = beltsOf(layout);
  const ids = ["sample-1", "sample-2"];
  const motion = new Map(ids.map((id) => [id, machine({ id })]));
  const flow = (states: Record<string, LiveMachine>, m = motion) => flowOf(belts, m, new Map(Object.entries(states)), T + 300_000).belts[0];
  const run = { "sample-1": live("running"), "sample-2": live("running") };
  assert.equal(flow(run).state, "moving");
  assert.equal(flow(run).perMin, 98);
  assert.equal(flow({ ...run, "sample-1": live("faulted") }).state, "still"); // stands, not emptied
  assert.equal(flow({ "sample-1": live("faulted"), "sample-2": live("idle", "Starved upstream") }).state, "empty");
  assert.equal(flow(run, new Map()).state, "unknown");
});

test("buffers fill from a mapped level that is fresh, and an empty one empties the belt", () => {
  const layout = sampleLayout(sampleMachines(2));
  const belts = beltsOf(layout);
  const level = (value: number, at: number) => [{ name: "Buffer level", unit: "units", points: [{ ts: iso(at), value }] }];
  const of = (value: number, at: number) => flowOf(belts, new Map([["sample-1", machine({ id: "sample-1", levels: level(value, at) })]]), new Map(), T + 600_000).belts[0];
  assert.equal(of(20, 590).share, 0.5);
  assert.equal(of(0, 590).state, "empty");
  assert.equal(of(20, -60).share, null); // older than ten minutes: not drawn
  assert.equal(of(20, -60).level, "old");
});

test("one shape stands for more products when they would blur, and the drawn rate is still the measured one", () => {
  assert.equal(perItem(98, 1), 1);
  assert.equal(perItem(98, 60), 50);
  assert.equal(perItem(0, 60), 1);
  for (const [rate, speed] of [[98, 1], [98, 60], [600, 10], [7, 5]] as const) {
    const k = perItem(rate, speed), spacing = 0.9;
    let metres = 0;
    for (let i = 0; i < 600; i++) metres += advance(rate, speed, k, spacing, 0.1);
    const drawn = (metres / spacing) * k / (60 * speed) * 60; // parts per minute of plant time
    assert.ok(Math.abs(drawn - rate) <= 0.02 * rate, `${drawn} for ${rate}`);
  }
});

test("items sit a spacing apart along the belt and move on with its phase; a long line keeps a bounded number", () => {
  assert.deepEqual(itemsOn(3, 1, 0.25), [0.25, 1.25, 2.25]);
  assert.deepEqual(itemsOn(3, 1, 1.25), [0.25, 1.25, 2.25]);
  assert.equal(spacingFor(30), 0.9);
  assert.ok(Math.ceil(5000 / spacingFor(5000)) <= MAX_ITEMS);
});

const stop = (from: number, to: number | null, reason: string, state: "stopped" | "faulted" = "stopped") =>
  ({ state, started_at: iso(from), ended_at: to == null ? null : iso(to), reason_code: null, reason_text: reason, planned: false });
const replay = {
  shift: { name: "A", day: "2026-03-10", start: iso(0), end: iso(28_800) }, as_of: iso(28_800),
  machines: [
    { id: "a", name: "Filler", stops: [stop(690, 1300, "Blocked downstream")], seen: [], buffers: [] },
    { id: "b", name: "Capper", stops: [stop(640, 1250, "Blocked downstream")], seen: [], buffers: [] },
    { id: "c", name: "Labeller", stops: [stop(600, 1200, "Jam at infeed", "faulted"), stop(4000, 4100, "Film broke")], seen: [], buffers: [] },
    { id: "d", name: "Packer", stops: [stop(30, 90, "Starved upstream"), stop(720, 1210, "Starved upstream")], seen: [], buffers: [] },
  ],
} as unknown as Replay;

test("jump to the next stop: a machine's own stop, not one that only waits", () => {
  assert.equal(nextStop(replay, T)?.name, "Labeller");
  assert.equal(nextStop(replay, T)?.at, T + 600_000);
  assert.equal(nextStop(replay, T + 600_000)?.at, T + 4_000_000);
  assert.equal(nextStop(replay, T + 5_000_000), null);
});

test("how one stop spread: who started waiting while it lasted, in that order", () => {
  const got = spreadOf(replay, T + 900_000)!;
  assert.equal(got.name, "Labeller");
  assert.equal(got.reason, "Jam at infeed");
  assert.deepEqual(got.waited.map((w) => [w.name, w.kind, w.afterSeconds]), [["Capper", "blocked", 40], ["Filler", "blocked", 90], ["Packer", "starved", 120]]);
  assert.equal(spreadOf(replay, T + 10_000), null);
});
