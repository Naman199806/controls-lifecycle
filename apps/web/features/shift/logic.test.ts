import { test } from "node:test";
import assert from "node:assert/strict";
import {
  CATEGORY_LABELS, dueText, isBigScreen, reportStatusText, shiftHref, sortActions, tileTone, trendLetter,
  windowText, citeText, statusCounts,
} from "./logic";
import { MOCK_BOARD, mockReport } from "./mock";
import type { MeetingAction } from "./types";

const act = (o: Partial<MeetingAction>): MeetingAction => ({
  id: "a", title: "x", category: "other", owner_name: null, due_on: null, status: "open", state: "open",
  carried: false, problem_key: null, meeting_day: "2026-12-08", incident_action_id: null, incident_id: null,
  incident_title: null, incident_href: null, created_at: "2026-12-08T07:00:00Z", done_at: null, ...o,
});

test("tile tones carry text, never color alone", () => {
  assert.deepEqual(tileTone("red"), { tone: "danger", text: "Off target" });
  assert.deepEqual(tileTone("green"), { tone: "success", text: "On target" });
  assert.deepEqual(tileTone("no_data"), { tone: "neutral", text: "No data" });
  assert.equal(trendLetter("red"), "✕");
  assert.equal(trendLetter("green"), "✓");
  assert.equal(trendLetter("no_data"), "–");
});

test("overdue actions sort first, then by due date, done last", () => {
  const got = sortActions([
    act({ id: "late", state: "open", due_on: "2026-12-12" }),
    act({ id: "done", state: "done", status: "done", due_on: "2026-12-01" }),
    act({ id: "over", state: "overdue", due_on: "2026-12-07" }),
    act({ id: "none", state: "open", due_on: null }),
    act({ id: "soon", state: "open", due_on: "2026-12-09" }),
  ]);
  assert.deepEqual(got.map((a) => a.id), ["over", "soon", "late", "none", "done"]);
});

test("due text reads relative to today", () => {
  assert.equal(dueText("2026-12-07", "2026-12-08"), "1 day overdue");
  assert.equal(dueText("2026-12-05", "2026-12-08"), "3 days overdue");
  assert.equal(dueText("2026-12-08", "2026-12-08"), "Due today");
  assert.equal(dueText("2026-12-09", "2026-12-08"), "Due tomorrow");
  assert.equal(dueText("2026-12-12", "2026-12-08"), "Due 2026-12-12");
  assert.equal(dueText(null, "2026-12-08"), "No due date");
});

test("window, status and href helpers", () => {
  assert.equal(windowText("2026-12-08T06:00:00Z", "2026-12-08T14:00:00Z"), "Dec 8, 06:00–14:00 UTC");
  assert.equal(windowText("2026-12-08T22:00:00Z", "2026-12-09T06:00:00Z"), "Dec 8, 22:00 – Dec 9, 06:00 UTC");
  assert.equal(reportStatusText("draft"), "Draft: not signed");
  assert.equal(reportStatusText("acknowledged"), "Acknowledged");
  assert.equal(shiftHref("line 1"), "/lines/line%201/shift");
  assert.equal(shiftHref("l1", "r1"), "/lines/l1/shift?report=r1");
  assert.equal(CATEGORY_LABELS.delivery, "Delivery");
  assert.equal(citeText(["F1", "F3"]), "F1, F3");
});

test("big-screen mode from the URL", () => {
  assert.equal(isBigScreen("tv"), true);
  assert.equal(isBigScreen(null), false);
  assert.equal(isBigScreen("phone"), false);
});

test("mock data is coherent", () => {
  const r = mockReport();
  const labels = new Set(r.sections.flatMap((s) => s.facts.map((f) => f.label)));
  assert.ok(r.narrative.lines.every((l) => l.cite_labels.every((c) => labels.has(c))));
  assert.equal(MOCK_BOARD.tiles.length, 4);
  assert.equal(MOCK_BOARD.trend.length, 7);
  assert.ok(MOCK_BOARD.problems.length <= 3);
  assert.deepEqual(statusCounts(MOCK_BOARD.tiles), { red: 2, green: 2, no_data: 0 });
});
