import assert from "node:assert/strict";
import { test } from "node:test";
import {
  captureError, clock, defaultDue, factLine, moveItem, needsReason, outcomeError, scopeHref, screensOf, stateLabel, timerOf,
} from "./meeting-logic";
import type { Meeting, MeetingItem } from "./meeting-types";

const item = (id: string, kind: string, over: Partial<MeetingItem> = {}): MeetingItem => ({
  id, position: 0, kind, title: kind, rule: "r", facts: [], planned_seconds: 120, spent_seconds: 0, notes: "", hidden: false, added_by_owner: false, ...over,
});

test("clock writes minutes and seconds", () => {
  assert.equal(clock(0), "0:00");
  assert.equal(clock(65), "1:05");
  assert.equal(clock(3600), "60:00");
  assert.equal(clock(-5), "-0:05");
});

test("timer: time left while inside the plan, time over after it", () => {
  assert.deepEqual(timerOf(120, 30), { text: "1:30 left", over: false, ratio: 0.25 });
  assert.deepEqual(timerOf(120, 150), { text: "0:30 over", over: true, ratio: 1 });
  assert.equal(timerOf(0, 40).text, "0:40");               // no plan: just the time spent
  assert.equal(timerOf(0, 40).over, false);
});

test("an item moves one place and stops at the ends", () => {
  assert.deepEqual(moveItem(["a", "b", "c"], "b", -1), ["b", "a", "c"]);
  assert.deepEqual(moveItem(["a", "b", "c"], "b", 1), ["a", "c", "b"]);
  assert.deepEqual(moveItem(["a", "b", "c"], "a", -1), ["a", "b", "c"]);
  assert.deepEqual(moveItem(["a", "b", "c"], "c", 1), ["a", "b", "c"]);
  assert.deepEqual(moveItem(["a", "b"], "zzz", 1), ["a", "b"]);
});

test("screens: attendance, each shown item in order, then the summary", () => {
  const m = { items: [item("1", "losses"), item("2", "book", { hidden: true }), item("3", "custom")] } as unknown as Meeting;
  assert.deepEqual(screensOf(m), [{ key: "attendance" }, { key: "item", id: "1" }, { key: "item", id: "3" }, { key: "summary" }]);
});

test("an action needs an owner and words; a decision needs only words", () => {
  const base = { kind: "action" as const, text: "Swap the sensor", ownerId: "u1", due_on: "2026-12-20", itemId: null };
  assert.equal(captureError(base, "2026-12-14"), "");
  assert.match(captureError({ ...base, text: "  " }, "2026-12-14"), /what/i);
  assert.match(captureError({ ...base, ownerId: "" }, "2026-12-14"), /owner/i);
  assert.match(captureError({ ...base, due_on: "2026-12-01" }, "2026-12-14"), /past/i);
  assert.equal(captureError({ kind: "decision", text: "Keep it", ownerId: "", due_on: "", itemId: null }, "2026-12-14"), "");
});

test("late and dropped need a reason; done does not", () => {
  assert.equal(needsReason("done"), false);
  assert.equal(needsReason("late"), true);
  assert.equal(needsReason("dropped"), true);
  assert.match(outcomeError("dropped", " "), /why/i);
  assert.equal(outcomeError("dropped", "Line retired"), "");
  assert.equal(outcomeError("done", ""), "");
});

test("state labels are plain words", () => {
  assert.equal(stateLabel("late"), "Late");
  assert.equal(stateLabel("open"), "Open");
  assert.equal(stateLabel("done"), "Done");
  assert.equal(stateLabel("dropped"), "Dropped");
});

test("each fact is one readable line", () => {
  assert.equal(factLine("losses", { label: "Jam", minutes: 40, stops: 3 }), "Jam: 40 min in 3 stops");
  assert.equal(factLine("tickets", { number: "#1007", title: "Fix guard", owner: "Ana", days_overdue: 13 }), "#1007 Fix guard (Ana), 13 days overdue");
  assert.equal(factLine("book", { ref: "BC-1", title: "New steps", waiting_days: 1 }), "BC-1 New steps, waiting 1 day");
  assert.equal(factLine("projects", { title: "Guard", health: "off_track", reason: "Due date passed 5 days ago." }), "Guard: off track. Due date passed 5 days ago.");
  assert.equal(factLine("kpis", { label: "OEE", value: 71, vs_last_points: -4, gap_to_goal: -9, target: 80 }), "OEE 71.0%: −4.0 pts vs last week, 9.0 pts under the goal of 80.0%");
  assert.equal(factLine("last_actions", { text: "Swap sensor", owner_name: "Ana", state: "late", due_on: "2026-12-10" }), "Swap sensor (Ana), due 2026-12-10: late");
});

test("the next due date is a week out", () => {
  assert.equal(defaultDue("2026-12-14"), "2026-12-21");
  assert.equal(defaultDue("2026-12-28"), "2027-01-04");
});

test("each scope links to its own review page", () => {
  assert.equal(scopeHref({ kind: "line", ref: "L1" }), "/lines/L1/review");
  assert.equal(scopeHref({ kind: "plant", ref: "P1" }, "2026-12-07"), "/plant/P1/review?week=2026-12-07");
  assert.equal(scopeHref({ kind: "department", ref: "npi", plantId: "P1" }), "/departments/npi/review?plant=P1");
  assert.equal(scopeHref({ kind: "department", ref: "npi", plantId: "P1" }, "2026-12-07"), "/departments/npi/review?plant=P1&week=2026-12-07");
});
