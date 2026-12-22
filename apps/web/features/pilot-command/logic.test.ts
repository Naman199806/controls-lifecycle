import { test } from "node:test";
import assert from "node:assert/strict";
import { change, day, fmt, noteText, sortItems, when } from "./logic";
import { MOCK_ITEMS, MOCK_PAGES } from "./mock";

test("worst running pilot first, finished pilots last", () => {
  const got = sortItems([
    { ...MOCK_ITEMS[0], status: "green" }, { ...MOCK_ITEMS[1], status: "red", ended: true },
    { ...MOCK_ITEMS[1], status: "red", ended: false, plan_id: "x" },
  ]);
  assert.deepEqual(got.map((i) => [i.status, i.ended]), [["red", false], ["green", false], ["red", true]]);
});

test("values read plainly", () => {
  assert.equal(fmt(null), "–");
  assert.equal(fmt(1234.56), "1,234.6");
  assert.equal(day(null), "never");
  assert.equal(day("2026-11-13"), "13 Nov");
  assert.equal(when("2026-11-13T06:05:00Z"), "13 Nov, 06:05 UTC");
  assert.equal(change({ key: "a", label: "a", unit: "min", baseline: 10, now: 15, change_pct: 50, direction: "worse" }), "+50%");
  assert.equal(noteText("S", "B"), "Subject: S\n\nB");
});

test("the samples agree with themselves", () => {
  for (const item of MOCK_ITEMS) {
    const page = MOCK_PAGES[item.plan_id];
    assert.equal(page.status, item.status);
    assert.equal(page.decision, item.decision);
    assert.equal(page.risks.length, item.risks);
    assert.equal(page.risks[0]?.message ?? null, item.top_risk);
    const states = page.checklist.map((c) => c.state);
    const decided = states.includes("no_go") ? "no_go" : states.includes("unknown") ? "not_yet" : "go";
    assert.equal(decided, page.decision);
  }
});
