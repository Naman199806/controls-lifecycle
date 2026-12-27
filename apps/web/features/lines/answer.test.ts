import { test } from "node:test";
import assert from "node:assert/strict";
import { lineAnswer, liveSummary, lossAction, numberChange } from "./answer";
import type { FocusNumber } from "../focus/types";

const n = (over: Partial<FocusNumber>): FocusNumber => ({ key: "downtime_minutes", label: "Downtime this week", unit: "minutes", this_week: 62, baseline_week: 95, change: -33, better: true, ...over });

test("the answer sentence: minutes lost this week against the baseline", () => {
  assert.deepEqual(lineAnswer([n({})], 4), { text: "62 minutes lost to stops this week, down from 95 in the baseline week.", tone: "good" });
  assert.deepEqual(lineAnswer([n({ this_week: 120, change: 25, better: false })], 4), { text: "120 minutes lost to stops this week, up from 95 in the baseline week.", tone: "bad" });
  assert.equal(lineAnswer([n({ this_week: 95, change: 0, better: null })], 2).text, "95 minutes lost to stops this week, the same as the baseline week.");
  assert.equal(lineAnswer([n({ this_week: 1, baseline_week: null, change: null, better: null })], 1).text, "1 minute lost to stops this week. No baseline to compare with yet.");
  assert.equal(lineAnswer([n({ this_week: 0, baseline_week: 40, change: -40 })], 0).text, "No minutes lost to stops this week, down from 40 in the baseline week.");
  assert.equal(lineAnswer([], 0).text, "No stop data for this line yet.");
  assert.equal(lineAnswer([n({ this_week: 386.44, baseline_week: 400 })], 3).text.startsWith("386 minutes"), true, "whole minutes");
});

test("each key number's change line says up or down from the baseline", () => {
  assert.equal(numberChange(n({})), "down from 95 min");
  assert.equal(numberChange(n({ key: "repeat_stops", unit: "stops", this_week: 2, baseline_week: 3.5, change: -1.5 })), "down from 3.5 stops");
  assert.equal(numberChange(n({ change: 4, this_week: 99 })), "up from 95 min");
  assert.equal(numberChange(n({ baseline_week: null, change: null })), "no baseline yet");
  assert.equal(numberChange(n({ change: 0 })), "same as baseline");
});

test("status now: how many machines run, named stops first", () => {
  assert.deepEqual(liveSummary([{ name: "A", state: "running" }, { name: "B", state: "stopped" }, { name: "C", state: "faulted" }]),
    { text: "1 of 3 machines running · stopped: B, C", state: "stopped" });
  assert.deepEqual(liveSummary([{ name: "A", state: "running" }]), { text: "All 1 machine running", state: "running" });
  assert.deepEqual(liveSummary([]), { text: "No live signal from this line", state: "unknown" });
  assert.deepEqual(liveSummary([{ name: "A", state: "unknown" }, { name: "B", state: "idle" }]), { text: "0 of 2 machines running", state: "idle" });
});

test("what is being done about the biggest loss: open work on that machine, else nothing yet", () => {
  const loss = { machine_id: "m1", machine: "Filler", fault: "E-101" };
  assert.deepEqual(lossAction(loss, [{ title: "Fix E-101", machine_id: "m1", href: "/i/1" }, { title: "Other", machine_id: "m2", href: "/i/2" }]),
    { text: "Being worked on: Fix E-101", href: "/i/1" });
  assert.deepEqual(lossAction(loss, [{ title: "x", machine_id: "m2", href: "/i/2" }]), { text: "Nothing open on Filler for this yet.", href: null });
  assert.equal(lossAction(null, []), null);
});

test("a baseline from another record is said, never compared (brief 357)", () => {
  const got = lineAnswer([n({ this_week: 39, baseline_week: 153, change: null, better: null })], 3, null, { week: "stop_log", baseline: "work_orders" });
  assert.deepEqual(got, { text: "39 minutes lost to stops this week, counted from the stop log. The baseline was counted from work orders, so the two are not compared.", tone: "neutral" });
  const same = { week: "stop_log", baseline: "stop_log" };
  assert.equal(lineAnswer([n({})], 4, null, same).text, lineAnswer([n({})], 4).text);
  assert.equal(numberChange(n({ change: null, better: null })), "not compared");
});
