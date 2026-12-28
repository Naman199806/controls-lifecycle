import { test } from "node:test";
import assert from "node:assert/strict";
import {
  agoLabel, applyResults, atTimeOnDayOf, coverageTone, defaultSplitAt, enqueue, mergeChoices, minutesLabel, parseQueue, pctLabel,
  searchReasons, visibleStops, waitingText,
} from "./logic";
import type { QueuedReason, StopQueueItem, StopReasonChoice } from "./types";

const T0 = Date.parse("2027-01-12T06:00:00Z");
const iso = (min: number) => new Date(T0 + min * 60000).toISOString();

function stop(id: string, startMin: number, dur: number | null, over: Partial<StopQueueItem> = {}): StopQueueItem {
  return {
    stop_id: id, segment: 0, machine_id: "m1", machine_name: "Filler", started_at: iso(startMin), ended_at: dur == null ? null : iso(startMin + dur),
    minutes: dur, running: dur == null, fault_code: null, ask_now: false, split: false, not_read_after: false, suggestion: null, ...over,
  };
}
const queued = (id: string, over: Partial<QueuedReason> = {}): QueuedReason => ({
  client_id: `c-${id}`, stop_id: id, segment: 0, reason_id: "jam", reason_label: "Jam", note: null, photo_id: null, photo_ref: null,
  confirmed_suggestion: false, at: iso(0), status: "waiting", ...over,
});
const tree: StopReasonChoice[] = [
  { id: "jam", label: "Jam at infeed", path: "Breakdown › Filler › Jam at infeed", big_loss: "breakdowns" },
  { id: "lbl", label: "Label roll empty", path: "Minor stop › Labeller › Label roll empty", big_loss: "minor_stops" },
  { id: "jam2", label: "Cap jam", path: "Minor stop › Capper › Cap jam", big_loss: "minor_stops" },
];

test("a stop with a reason queued on this phone leaves the list at once; another part of it stays", () => {
  const stops = [stop("a", 0, 12), stop("b", 20, 5), stop("b", 25, 5, { segment: 1, split: true })];
  const left = visibleStops(stops, [queued("b", { segment: 1 })]);
  assert.deepEqual(left.map((s) => `${s.stop_id}:${s.segment}`), ["a:0", "b:0"]);
  assert.equal(visibleStops(stops, []).length, 3);
});

test("the same entry queued twice (a double tap) is kept once", () => {
  const q = enqueue(enqueue([], queued("a")), queued("a"));
  assert.equal(q.length, 1);
  assert.equal(enqueue(q, queued("b")).length, 2);
});

test("results: saved and duplicate are done, a refusal stays with its reason, unanswered entries wait", () => {
  const q = [queued("a"), queued("b"), queued("c"), queued("d")];
  const left = applyResults(q, [
    { client_id: "c-a", status: "saved" }, { client_id: "c-b", status: "duplicate" },
    { client_id: "c-c", status: "rejected", message: "That stop no longer exists." },
  ]);
  assert.deepEqual(left.map((x) => [x.client_id, x.status]), [["c-c", "rejected"], ["c-d", "waiting"]]);
  assert.equal(left[0].error, "That stop no longer exists.");
});

test("a damaged saved queue is ignored, not a crash", () => {
  assert.deepEqual(parseQueue("not json"), []);
  assert.deepEqual(parseQueue('{"a":1}'), []);
  assert.equal(parseQueue(JSON.stringify([queued("a"), { client_id: 3 }, null, { ...queued("b"), segment: 2 }])).length, 1);
  assert.equal(waitingText(0), "");
  assert.equal(waitingText(1), "1 reason waiting to send");
  assert.equal(waitingText(3), "3 reasons waiting to send");
});

test("search finds words in the name or the path; names starting with the words come first; nothing typed finds nothing", () => {
  assert.deepEqual(searchReasons(tree, "jam").map((r) => r.id), ["jam", "jam2"]);
  assert.deepEqual(searchReasons(tree, "capper jam").map((r) => r.id), ["jam2"]);
  assert.deepEqual(searchReasons(tree, "minor").map((r) => r.id), ["jam2", "lbl"]);
  assert.deepEqual(searchReasons(tree, "  "), []);
  assert.equal(searchReasons(tree, "zzz").length, 0);
  assert.equal(searchReasons(tree, "a", 2).length, 2);
});

test("labels: minutes, ago and percentages", () => {
  assert.equal(minutesLabel(null), "still running");
  assert.equal(minutesLabel(12.4), "12 min");
  assert.equal(minutesLabel(65), "1 h 05 min");
  const now = new Date(iso(120));
  assert.equal(agoLabel(iso(119.6), now), "just now");
  assert.equal(agoLabel(iso(100), now), "20 min ago");
  assert.equal(agoLabel(iso(0), now), "2 h ago");
  assert.equal(agoLabel(iso(-60 * 30), now), "yesterday");
  assert.equal(pctLabel(null), "—");
  assert.equal(pctLabel(75), "75%");
  assert.equal(pctLabel(33.3), "33.3%");
});

test("coverage tone: no downtime is neutral, never green", () => {
  assert.equal(coverageTone(null), "none");
  assert.equal(coverageTone(100), "good");
  assert.equal(coverageTone(80), "good");
  assert.equal(coverageTone(79.9), "warn");
  assert.equal(coverageTone(49), "bad");
});

test("the split time starts in the middle of the stop, and a typed time is read on the stop's own day", () => {
  assert.equal(defaultSplitAt(iso(0), iso(30)), iso(15));
  assert.equal(defaultSplitAt(iso(0), iso(31)), iso(16), "to the minute");
  const at = atTimeOnDayOf(iso(0), "07:05");
  assert.ok(at && new Date(at).getHours() === 7 && new Date(at).getMinutes() === 5);
  assert.equal(atTimeOnDayOf(iso(0), "25"), null);
  assert.equal(atTimeOnDayOf(iso(0), ""), null);
});

test("same cause: offers short stops of the same machine in a chain no more than 30 minutes apart", () => {
  const a = stop("a", 0, 3), b = stop("b", 10, 4), c = stop("c", 40, 3), far = stop("far", 120, 3);
  const other = stop("o", 5, 3, { machine_id: "m2" }), long = stop("l", 20, 15), running = stop("r", 50, null);
  const all = [a, b, c, far, other, long, running];
  assert.deepEqual(mergeChoices(all, a, 10).map((s) => s.stop_id), ["b", "c"]);
  assert.deepEqual(mergeChoices(all, b, 10).map((s) => s.stop_id), ["a", "c"]);
  assert.deepEqual(mergeChoices(all, far, 10), []);
  assert.deepEqual(mergeChoices(all, long, 10), [], "a long stop gets its own reason");
  assert.deepEqual(mergeChoices(all, running, 10), []);
});

test("same cause never offers more than five stops at once", () => {
  const many = Array.from({ length: 8 }, (_, i) => stop(`s${i}`, i * 6, 3));
  assert.equal(mergeChoices(many, many[0], 10).length, 4);
});

test("atTimeOnDayOf: a split time after midnight belongs to the next day", () => {
  const start = new Date(2026, 11, 14, 23, 50).toISOString();
  const at = atTimeOnDayOf(start, "00:05");
  assert.equal(at, new Date(2026, 11, 15, 0, 5).toISOString());
});
