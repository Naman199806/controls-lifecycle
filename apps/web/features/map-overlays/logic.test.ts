import { test } from "node:test";
import assert from "node:assert/strict";
import { sampleReplay, sampleShifts, sampleSignals, sampleTasks } from "./mock";
import { combine, constraintMarks, healthMarks, heatMarks, lostMs, OVERLAYS, pmMarks } from "./overlays";
import { constraintAt, constraintTimeline, frameAt, replayEnd, waitingKind } from "./replay";
import type { Replay, ReplayStop } from "./types";
import { statusOf } from "../line-map/state";

const T0 = Date.parse("2026-11-02T06:00:00Z");
const min = (n: number) => new Date(T0 + n * 60_000).toISOString();
const stop = (from: number, to: number | null, over: Partial<ReplayStop> = {}): ReplayStop =>
  ({ state: "stopped", started_at: min(from), ended_at: to == null ? null : min(to), reason_code: null, reason_text: "Jam", planned: false, ...over });

function replay(machines: Array<{ id: string; stops?: ReplayStop[]; seen?: [string, string][] }>): Replay {
  const shift = { name: "A", day: "2026-11-02", start: min(0), end: min(480) };
  return {
    line_id: "l", tz: "UTC", as_of: min(5000), shifts: [shift], shift, unassigned_stops: 0, basis: "",
    machines: machines.map((m) => ({ id: m.id, name: m.id, stops: m.stops ?? [], seen: m.seen ?? [[min(0), min(480)]], buffers: [] })),
  };
}

test("every overlay states its rule and source", () => {
  assert.deepEqual(OVERLAYS.map((o) => o.id), ["heat", "pm", "health", "constraint"]);
  for (const o of OVERLAYS) assert.ok(o.rule.length > 40 && o.source.length > 5, o.id);
});

test("replay: stopped, faulted, waiting, running and no record are told apart", () => {
  const r = replay([
    { id: "a", stops: [stop(10, 20, { state: "faulted", reason_text: "Overload" })] },
    { id: "b", stops: [stop(10, 20, { reason_text: "Starved upstream" })] },
    { id: "c", seen: [] },
    { id: "d", stops: [stop(10, null)], seen: [] },
  ]);
  const at = (m: number) => Object.fromEntries(frameAt(r, T0 + m * 60_000).map((x) => [x.id, statusOf(x).state]));
  assert.deepEqual(at(5), { a: "running", b: "running", c: "nodata", d: "nodata" });
  assert.deepEqual(at(15), { a: "faulted", b: "starved", c: "nodata", d: "stopped" });
  assert.deepEqual(at(30), { a: "running", b: "running", c: "nodata", d: "stopped" });
  assert.equal(statusOf(frameAt(r, T0 + 15 * 60_000)[0]).reason, "Overload");
  assert.equal(waitingKind({ reason_code: "BLOCKED", reason_text: null }), "blocked");
  assert.equal(waitingKind({ reason_code: null, reason_text: "starved and blocked" }), null);
});

test("replay: a buffer level counts only while it is fresh", () => {
  const r = replay([{ id: "a" }]);
  r.machines[0].buffers = [{ name: "Buffer level", unit: "units", points: [{ ts: min(1), value: 7 }] }];
  assert.equal(frameAt(r, T0 + 5 * 60_000)[0].parameters[0].last_value, 7);
  assert.equal(frameAt(r, T0 + 30 * 60_000)[0].parameters.length, 0);
  assert.equal(frameAt(r, T0)[0].parameters.length, 0);
});

test("replay: a running shift ends now, a finished one at its end", () => {
  const r = replay([]);
  assert.equal(replayEnd(r), T0 + 480 * 60_000);
  assert.equal(replayEnd({ ...r, as_of: min(60) }), T0 + 60 * 60_000);
  assert.equal(replayEnd({ ...r, shift: null }), 0);
});

test("minutes lost: overlaps once, planned time taken out, open stops run to the moment shown", () => {
  const stops = [stop(0, 30), stop(20, 40), stop(30, 35, { planned: true }), stop(100, null)];
  assert.equal(lostMs(stops, T0, T0 + 480 * 60_000) / 60_000, 40 - 5 + 380);
  assert.equal(lostMs(stops, T0, T0 + 10 * 60_000) / 60_000, 10);
});

test("heat: the most minutes is the strongest, none is level 0, no record is said", () => {
  const r = replay([{ id: "a", stops: [stop(0, 60)] }, { id: "b", stops: [stop(0, 10)] }, { id: "c" }, { id: "d", seen: [] }]);
  const marks = heatMarks(r, T0 + 480 * 60_000);
  assert.deepEqual(["a", "b", "c", "d"].map((id) => [marks.get(id)!.level, marks.get(id)!.text]),
    [[3, "60 min lost"], [1, "10 min lost"], [0, "0 min lost"], [0, "Lost time: no record"]]);
});

test("PM: overdue, due soon, not due, never done and none", () => {
  const now = Date.parse("2026-12-01T00:00:00Z");
  const task = (machine_id: string, every: number | null, done: string | null, status = "active") =>
    ({ machine_id, title: "Grease", status, interval_days: every, last_done_at: done });
  const marks = pmMarks([
    task("a", 7, "2026-11-01T00:00:00Z"), task("a", 7, "2026-11-02T00:00:00Z"), task("b", 30, "2026-11-04T00:00:00Z"),
    task("c", 90, "2026-11-01T00:00:00Z"), task("d", 30, null), task("e", 7, "2020-01-01T00:00:00Z", "retired"), task("e", null, null),
  ], ["a", "b", "c", "d", "e"], now);
  assert.deepEqual([...marks.values()].map((m) => [m.level, m.text]), [
    [3, "PM overdue: Grease +1"], [2, "PM due in 3 d: Grease"], [0, "PM not due"], [1, "PM: no last-done date"], [0, "No PM by date"]]);
});

test("data health: quiet tags counted from the data-quality findings", () => {
  const signal = (machine_id: string, code?: string, ongoing = true) =>
    ({ machine_id, findings: code ? [{ code, ongoing, since: min(0) }] : [] });
  const marks = healthMarks([signal("a", "frozen"), signal("a"), signal("b", "frozen"), signal("c", "gap"), signal("d", "frozen", false)],
    ["a", "b", "c", "d", "e"], () => "06:00");
  assert.deepEqual([...marks.values()].map((m) => [m.level, m.text]), [
    [2, "1 of 2 tags quiet since 06:00"], [3, "1 of 1 tags quiet since 06:00"], [0, "1 tags reporting"], [0, "1 tags reporting"], [1, "No tags mapped"]]);
  assert.equal(healthMarks(null, ["a"], String).get("a")!.text, "No live connection");
});

test("constraint: the one that never waits, by share of the shift; a tie names none", () => {
  const r = replay([{ id: "a", stops: [stop(30, 90, { reason_text: "Blocked downstream" })] }, { id: "b" }]);
  const timeline = constraintTimeline(r);
  assert.equal(timeline.length, 480);
  assert.equal(constraintAt(timeline, T0 + 10 * 60_000), null);
  assert.equal(constraintAt(timeline, T0 + 200 * 60_000), "b");
  const marks = constraintMarks(timeline, ["a", "b"], T0 + 480 * 60_000);
  assert.equal(marks.get("a")!.text, "Constraint 0% of shift");
  assert.ok(marks.get("b")!.text === "Constraint 94% of shift" && marks.get("b")!.level === 3);
  const tied = constraintTimeline(replay([{ id: "a" }, { id: "b" }]));
  assert.equal(constraintMarks(tied, ["a"], T0 + 480 * 60_000).get("a")!.text, "Constraint: cannot tell");
});

test("sample history: whole shifts, a constraint that can be told, marks for every machine", () => {
  const now = Date.parse("2026-12-21T12:00:00Z");
  const machines = [{ id: "m1", name: "One" }, { id: "m2", name: "Two" }, { id: "m3", name: "Three" }];
  const shifts = sampleShifts(now);
  assert.equal(shifts[0].start, "2026-12-20T22:00:00.000Z");
  assert.ok(shifts.every((s) => Date.parse(s.end) <= now));
  const r = sampleReplay("l", machines, shifts[1].start, now);
  assert.equal(r.shift!.start, shifts[1].start);
  const timeline = constraintTimeline(r);
  assert.equal(constraintAt(timeline, replayEnd(r) - 1), "m2");
  const all = combine([heatMarks(r, replayEnd(r)), pmMarks(sampleTasks(machines, now), ["m1", "m2", "m3"], now),
    healthMarks(sampleSignals(machines, now), ["m1", "m2", "m3"], String), constraintMarks(timeline, ["m1", "m2", "m3"], replayEnd(r))]);
  assert.deepEqual([...all.values()].map((m) => m.length), [4, 4, 4]);
});
