import assert from "node:assert/strict";
import { test } from "node:test";
import { contributions, disagreements, explanationText, freshnessText, inputsFromTotals, lastNWeeks, latestSeen, parseInputs } from "./explain";

test("contributions: top 3 by minutes with shares, the rest summed", () => {
  const c = contributions([
    { label: "Filler jam", minutes: 80 }, { label: "Labeler fault", minutes: 60 }, { label: "Cap feed", minutes: 40 },
    { label: "Wrapper", minutes: 15 }, { label: "Door open", minutes: 5 },
  ])!;
  assert.deepEqual(c.top.map((x) => x.label), ["Filler jam", "Labeler fault", "Cap feed"]);
  assert.deepEqual(c.top.map((x) => x.sharePct), [40, 30, 20]);
  assert.equal(c.otherMinutes, 20);
  assert.equal(c.totalMinutes, 200);
});

test("contributions: same label adds up, ties go by label, bad values are ignored", () => {
  const c = contributions([{ label: "B", minutes: 10 }, { label: "A", minutes: 10 }, { label: "B", minutes: 5 }, { label: "X", minutes: NaN }, { label: "Y", minutes: -4 }, { label: "Z", minutes: 0 }])!;
  assert.deepEqual(c.top.map((x) => [x.label, x.minutes]), [["B", 15], ["A", 10]]);
  assert.equal(c.otherMinutes, 0);
});

test("contributions: the shares and the rest always add back to the total", () => {
  const c = contributions([{ label: "a", minutes: 33.3 }, { label: "b", minutes: 33.3 }, { label: "c", minutes: 33.3 }, { label: "d", minutes: 0.1 }])!;
  assert.equal(c.top.length, 3);
  assert.ok(Math.abs(c.top.reduce((s, x) => s + x.minutes, 0) + c.otherMinutes - c.totalMinutes) < 0.11);
});

test("contributions: nothing to share out is null", () => {
  assert.equal(contributions([]), null);
  assert.equal(contributions([{ label: "a", minutes: 0 }]), null);
});

test("inputsFromTotals picks the inputs of that KPI only", () => {
  const t = { run_minutes: 1980, planned_production_minutes: 2400, good_count: 5 };
  assert.deepEqual(inputsFromTotals("availability", t).map((i) => i.value), ["1,980", "2,400"]);
  assert.deepEqual(inputsFromTotals("availability", t).map((i) => i.label), ["Run time (min)", "Planned production time (min)"]);
  assert.deepEqual(inputsFromTotals("nope", t), []);
  assert.deepEqual(inputsFromTotals("oee", null), []);
});

test("parseInputs splits the library line into label and value", () => {
  assert.deepEqual(parseInputs("run minutes 1980, planned production minutes 2400"), [
    { label: "Run minutes", value: "1980" }, { label: "Planned production minutes", value: "2400" }]);
  assert.deepEqual(parseInputs("availability x performance x quality"), [{ label: "availability x performance x quality", value: "" }]);
  assert.deepEqual(parseInputs(""), []);
});

test("lastNWeeks: oldest first, at most 8, gaps kept", () => {
  const s = Array.from({ length: 10 }, (_, i) => ({ period_start: `2026-10-${String(10 + i).padStart(2, "0")}`, value: i === 4 ? null : i }));
  const w = lastNWeeks([...s].reverse());
  assert.equal(w.length, 8);
  assert.deepEqual(w, [2, 3, null, 5, 6, 7, 8, 9]);
});

test("freshness: newest signal wins and is written in plain time", () => {
  const now = Date.parse("2026-12-18T12:00:00Z");
  assert.equal(latestSeen(["2026-12-18T11:00:00Z", null, "2026-12-18T11:50:00Z", "junk"]), "2026-12-18T11:50:00Z");
  assert.equal(latestSeen([null]), null);
  assert.equal(freshnessText("2026-12-18T11:50:00Z", now), "Updated 10 min ago");
  assert.equal(freshnessText("2026-12-18T11:59:30Z", now), "Updated just now");
  assert.equal(freshnessText("2026-12-18T06:00:00Z", now), "Updated 6 h ago");
  assert.equal(freshnessText("2026-12-10T12:00:00Z", now), "Updated 8 days ago");
  assert.equal(freshnessText(null, now), "No signal seen yet");
});

const cur = { kpi: "oee", ownerId: "L1", value: 63.9, period: "latest KPI week" };

test("disagreements: same written value is not a disagreement", () => {
  assert.deepEqual(disagreements(cur, [{ ...cur, value: 63.94, page: "/a" }]), []);
});

test("disagreements: the reason is the period, then the scope, then the source", () => {
  const d = disagreements(cur, [
    { ...cur, value: 60.7, period: "last week" },
    { ...cur, value: 58.1, scope: "night shift" },
    { ...cur, value: 61.0 },
    { ...cur, ownerId: "L2", value: 10 }, { ...cur, kpi: "availability", value: 10 },
  ]);
  assert.equal(d.length, 3);
  assert.match(d[0].why, /Different period: last week/);
  assert.match(d[1].why, /Different scope: night shift, not whole line/);
  assert.match(d[2].why, /different source or at a different time/);
});

test("disagreements: duplicates collapse and the list is capped", () => {
  const seen = Array.from({ length: 12 }, (_, i) => ({ ...cur, value: 50 + i, period: `p${i}` }));
  assert.equal(disagreements(cur, [...seen, ...seen]).length, 4);
  assert.equal(disagreements(cur, [seen[0], seen[0]]).length, 1);
});

test("explanationText reads as an email, numbers as shown", () => {
  const text = explanationText({
    kpi: "downtime_minutes", value: 184, owner: "Line 2", period: "this week", status: "Live", inputs: [{ label: "Unplanned downtime (min)", value: "184" }],
    contributions: contributions([{ label: "Filler jam", minutes: 80 }, { label: "Cap feed", minutes: 104 }]), trend: [150, 170, 184], freshness: "Updated 5 min ago",
    disagreements: [{ other: { ...cur, kpi: "downtime_minutes", value: 120, period: "today" }, why: "Different period: today, not this week." }],
  });
  assert.match(text, /^Downtime, Line 2, this week: 184 min/);
  assert.match(text, /Formula: Unplanned stop minutes/);
  assert.match(text, /1\. Cap feed: 104 min \(56\.5%\)/);
  assert.match(text, /Data: Live\. Updated 5 min ago/);
  assert.match(text, /Also shown elsewhere: 120 min \(today\)\. Different period/);
});
