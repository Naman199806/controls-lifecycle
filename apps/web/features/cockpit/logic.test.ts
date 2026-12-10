import { test } from "node:test";
import assert from "node:assert/strict";
import { dayLabel, minutesLabel, money, pct, todayCount, trendLabel } from "./logic";
import { mockCockpit } from "./mock";

test("percent and money formatting", () => {
  assert.equal(pct(0.7834), "78.3%");
  assert.equal(pct(null), "—");
  assert.equal(money(54000), "$54,000");
  assert.equal(money(37499.6), "$37,500");
});

test("minutes read as hours past an hour", () => {
  assert.equal(minutesLabel(30), "30 min");
  assert.equal(minutesLabel(270), "4 h 30 min");
  assert.equal(minutesLabel(120), "2 h");
});

test("trend sentence", () => {
  assert.equal(trendLabel("down", -2.46), "Down 2.5 points against last week");
  assert.equal(trendLabel("up", 1), "Up 1 points against last week");
  assert.equal(trendLabel("flat", 0), "Flat against last week");
  assert.equal(trendLabel("unknown", null), "No earlier week to compare");
});

test("day label and today count", () => {
  assert.equal(dayLabel("2026-12-09"), "Dec 9");
  assert.equal(dayLabel(null), "");
  assert.equal(todayCount(7, 9), "7 of 9");
  assert.equal(todayCount(3, 3), "3");
});

test("the offline sample mirrors the API: at most 7, ranked, each with a reason", async () => {
  const c = mockCockpit("line-a1");
  assert.ok(c.do_today.items.length <= 7);
  assert.deepEqual(c.do_today.items.map((i) => i.rank), c.do_today.items.map((_, n) => n + 1));
  assert.ok(c.do_today.items.every((i) => i.why.length > 0 && i.rule.length > 0 && i.href.startsWith("/")));
  const scores = c.do_today.items.map((i) => i.score);
  assert.deepEqual(scores, [...scores].sort((a, b) => b - a));
  assert.ok(c.losses.rows.length <= 3);
  assert.equal(c.losses.rows[0].dollars, Math.round((c.losses.rows[0].minutes / 60) * c.losses.cost_per_hour));
});

test("an unknown line gets the empty cockpit that says what to connect", () => {
  const c = mockCockpit("some-new-line");
  assert.equal(c.health.state, "unknown");
  assert.equal(c.do_today.items.length, 0);
  assert.match(c.health.empty ?? "", /Upload a MES/);
  assert.equal(c.projects, null);
});

// Brief 144: Home (this cockpit) and the line story read the same week, so OEE and the top loss agree page to page.
test("demo cockpit shows the same OEE and top losses as the line's KPI week", async () => {
  const { DEMO_LINE_KPIS } = await import("../kpis/demo-data");
  const c = mockCockpit("line-a1");
  assert.equal(c.health.week.oee, DEMO_LINE_KPIS.current.oee);
  assert.equal(c.health.today.oee, DEMO_LINE_KPIS.trend[DEMO_LINE_KPIS.trend.length - 1].oee);
  assert.deepEqual(c.losses.rows.map((r) => [r.label, r.minutes]),
    DEMO_LINE_KPIS.top_losses.slice(0, 3).map((l) => [l.reason_text, l.minutes]));
  for (const i of c.do_today.items) assert.doesNotMatch(i.href, /\/incidents\/i\d|changes\/cr1$/);
});
