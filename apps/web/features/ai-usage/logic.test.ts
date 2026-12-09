import { test } from "node:test";
import assert from "node:assert/strict";
import { BUDGET_LABEL, BUDGET_TONE, barWidth, featureLabel, monthLabel, ms, parseCap, pct, usd } from "./logic";
import { mockUsage, setMockBudget } from "./mock";

test("money, percent and time", () => {
  assert.equal(usd(9.194), "$9.19");
  assert.equal(usd(1234.5), "$1,234.50");
  assert.equal(usd(0.004), "<$0.01");
  assert.equal(usd(0), "$0.00");
  assert.equal(usd(null), "—");
  assert.equal(pct(0.2234), "22%");
  assert.equal(pct(null), "—");
  assert.equal(ms(850), "850 ms");
  assert.equal(ms(4200), "4.2 s");
  assert.equal(ms(null), "—");
});

test("labels", () => {
  assert.equal(monthLabel("2026-12"), "December 2026");
  assert.equal(featureLabel("fault_trace"), "Fault trace");
  assert.equal(BUDGET_LABEL.exhausted, "Budget used up");
  assert.equal(BUDGET_TONE.warn, "accent");
});

test("bars are clamped and a missing cap is an empty bar", () => {
  assert.equal(barWidth(null), 0);
  assert.equal(barWidth(140), 100);
  assert.equal(barWidth(-3), 0);
  assert.equal(barWidth(82.4), 82);
});

test("cap input accepts dollars and rejects the rest", () => {
  assert.equal(parseCap("25"), 25);
  assert.equal(parseCap(" $1,250.50 "), 1250.5);
  assert.equal(parseCap("0"), 0);
  assert.equal(parseCap("-5"), null);
  assert.equal(parseCap("12.345"), null);
  assert.equal(parseCap("abc"), null);
  assert.equal(parseCap("99999999"), null);
  assert.equal(parseCap(""), null);
});

test("the sample month adds up and the sample budget walks through every state", () => {
  setMockBudget(null);
  const u = mockUsage();
  assert.equal(u.calls, u.by_feature.reduce((a, x) => a + x.calls, 0));
  assert.equal(Math.round(u.cost_usd * 100) / 100, 11.62);
  assert.equal(u.budget.state, "unlimited");
  assert.deepEqual(u.by_feature.map((x) => x.cost_usd), [...u.by_feature].map((x) => x.cost_usd).sort((a, b) => b - a));
  assert.equal(setMockBudget(100).state, "ok");
  assert.equal(setMockBudget(14).state, "warn");
  assert.equal(setMockBudget(10).state, "exhausted");
  assert.match(setMockBudget(10).message, /search results with citations/);
  setMockBudget(null);
});
