import { test } from "node:test";
import assert from "node:assert/strict";
import { sampleDataQuality } from "./sample";
import {
  affectedText, answerText, fixText, gapText, hhmm, minutesText, problemsFirst, sinceText, trustSummary, windowHours,
} from "./logic";
import type { Trust } from "./types";

const trust = (p: Partial<Trust>): Trust => ({ status: "trusted", label: "Trusted", reasons: [], gaps: [], minutes_affected: 0, ...p });

test("keeps the window inside what the API reads", () => {
  assert.equal(windowHours(7), 168);
  assert.equal(windowHours(30), 168);
  assert.equal(windowHours(0.01), 1);
});

test("formats UTC times and minutes", () => {
  assert.equal(hhmm("2026-03-10T06:05:00Z"), "06:05");
  assert.equal(minutesText(0.4), "under a minute");
  assert.equal(minutesText(12), "12 min");
  assert.equal(minutesText(150), "2.5 h");
});

test("says a gap is shown and never filled in", () => {
  assert.equal(gapText({ start: "2026-03-10T10:02:00Z", end: "2026-03-10T10:14:00Z", minutes: 12 }),
    "Gap 10:02 to 10:14 UTC (12 min): shown, not filled in");
});

test("summarises each trust state", () => {
  assert.match(trustSummary(trust({})), /^Trusted/);
  assert.equal(trustSummary(trust({ status: "not_enough_data", reasons: ["no reject count signal is mapped"] })),
    "Not enough data: no reject count signal is mapped");
  const t = trustSummary(trust({ status: "check", reasons: ["good count: frozen"], minutes_affected: 20,
    gaps: [{ start: "2026-03-10T10:02:00Z", end: "2026-03-10T10:14:00Z", minutes: 12 }] }));
  assert.ok(t.includes("Check this (20 min affected)"));
  assert.ok(t.includes("not filled in"));
});

test("words since-when and where to fix", () => {
  const base = { since: "2026-03-10T14:02:00Z", end: null, ongoing: true, minutes: 30 };
  assert.equal(sinceText(base), "since 14:02 UTC, still going on");
  assert.equal(sinceText({ ...base, end: "2026-03-10T14:32:00Z", ongoing: false }), "14:02 to 14:32 UTC");
  assert.equal(fixText("connection"), "Check the connection");
  assert.equal(fixText("mapping"), "Check the mapping");
  assert.equal(fixText(null), null);
});

test("lists problems before notes", () => {
  const sorted = problemsFirst(sampleDataQuality("line-a1", "Line A1").problems);
  assert.deepEqual(sorted.map((f) => f.severity), ["problem", "note"]);
});

test("answers from the summary", () => {
  const d = sampleDataQuality("line-a1", "Line A1");
  assert.equal(answerText(d).tone, "bad");
  assert.equal(answerText({ ...d, monitored: false }).tone, "neutral");
  assert.match(affectedText(d.kpis.performance, d.hours), /of the last 24 h/);
  assert.equal(affectedText(d.kpis.availability, d.hours), "none");
});
