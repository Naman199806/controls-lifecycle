import { test } from "node:test";
import assert from "node:assert/strict";
import { DEMO_HISTORY, DEMO_PROPOSALS, DEMO_TOP_ID } from "./demo-data";
import {
  counts, formatPercentRange, formatRange, fromForm, groupByLoss, paybackRows, paybackText, statusActions, toForm,
  topOpportunity,
} from "./logic";

test("ranges and payback read plainly", () => {
  assert.equal(formatRange({ low: 1800, high: 2600 }), "1,800 – 2,600");
  assert.equal(formatRange({ low: 500, high: 500 }), "500");
  assert.equal(formatRange(null), "—");
  assert.equal(formatRange({ low: 24.25, high: 48 }, 1, "min"), "24.3 – 48 min");
  assert.equal(formatPercentRange({ low: 0.3, high: 0.6 }), "30 – 60%");
  assert.equal(paybackText(null), "Enter the costs to estimate");
  assert.equal(paybackText({ low: 0.8, high: 2.3 }), "0.8 – 2.3 months");
  assert.equal(paybackText({ low: 1.2, high: null }), "1.2 months at best; may not pay back");
  assert.equal(paybackText({ low: null, high: null }), "Does not pay back");
});

test("cards group by loss, biggest first, short term before long term", () => {
  const groups = groupByLoss(DEMO_PROPOSALS);
  assert.equal(groups[0].machineName, "Filler PLC cell");
  assert.ok(groups.every((g, i) => i === 0 || g.minutesPerWeek <= groups[i - 1].minutesPerWeek));
  for (const g of groups) {
    const h = g.items.map((p) => p.horizon);
    assert.deepEqual(h, [...h].sort((a, b) => (a === "short" ? 0 : 1) - (b === "short" ? 0 : 1)));
  }
  assert.equal(groups.reduce((n, g) => n + g.items.length, 0), DEMO_PROPOSALS.length);
});

test("status actions mirror the store transitions", () => {
  assert.deepEqual(statusActions("draft").map((a) => a.to), ["accepted", "rejected"]);
  assert.deepEqual(statusActions("accepted").map((a) => a.to), ["done", "rejected", "draft"]);
  assert.deepEqual(statusActions("rejected").map((a) => a.to), ["draft"]);
  assert.deepEqual(statusActions("done"), []);
  assert.ok(statusActions("draft").find((a) => a.to === "rejected")?.needsReason);
});

test("form round trip keeps every input and converts the reduction to a share", () => {
  const p = DEMO_PROPOSALS[0];
  const f = toForm(p.inputs);
  assert.equal(f.reductionLow, "40");
  assert.deepEqual(fromForm(f, p.inputs), { ...p.inputs, value: { ...p.inputs.value!, note: p.inputs.value!.note } });
  const edited = fromForm({ ...f, partsLow: "1,000", partsHigh: "" }, p.inputs);
  assert.deepEqual(edited.parts_cost, { low: 1000, high: 1000 });
  assert.equal(fromForm({ ...f, partsLow: "", partsHigh: "" }, p.inputs).parts_cost, null);
  assert.equal(fromForm({ ...f, valueMethod: "none" }, p.inputs).value, null);
  assert.deepEqual(fromForm({ ...f, valueMethod: "flat", rate: "12", valueNote: "" }, p.inputs).value,
    { method: "flat", margin_per_unit: null, units_per_minute: null, rate_per_minute: 12, note: null });
});

test("bad form input is refused before it reaches the API", () => {
  const p = DEMO_PROPOSALS[0];
  const f = toForm(p.inputs);
  assert.throws(() => fromForm({ ...f, partsLow: "9", partsHigh: "3" }, p.inputs), /low is above high/);
  assert.throws(() => fromForm({ ...f, labourRate: "-2" }, p.inputs), /negative/);
  assert.throws(() => fromForm({ ...f, reductionHigh: "150" }, p.inputs), /100%/);
  assert.throws(() => fromForm({ ...f, reductionLow: "", reductionHigh: "" }, p.inputs), /required/);
  assert.throws(() => fromForm({ ...f, valueMethod: "margin", margin: "" }, p.inputs), /margin/);
  assert.throws(() => fromForm({ ...f, weeks: "abc" }, p.inputs), /number/);
});

test("demo data comes from the calculator: versioned, inputs echoed, best case never worse than worst", () => {
  for (const p of DEMO_PROPOSALS) {
    assert.equal(p.calculator_version, p.payback.calculator_version);
    assert.deepEqual(p.payback.inputs, p.inputs);
    assert.ok(p.sources.length >= 1 && p.sources[0].id === "loss");
    if (p.payback.net_3yr) assert.ok(p.payback.net_3yr.low! <= p.payback.net_3yr.high!);
    assert.ok(DEMO_HISTORY[p.id]?.[0].to_status === "draft");
    assert.ok(paybackRows(p.payback).every((r) => r.label && r.value));
  }
  assert.ok(DEMO_PROPOSALS.some((p) => p.payback.payback_months == null), "one proposal still needs its costs");
  assert.ok(DEMO_PROPOSALS.some((p) => p.horizon === "long") && DEMO_PROPOSALS.some((p) => p.horizon === "short"));
});

test("top opportunity: open proposal with the best worst-case net", () => {
  assert.equal(topOpportunity(DEMO_PROPOSALS)?.id, DEMO_TOP_ID);
  assert.equal(topOpportunity(DEMO_PROPOSALS.filter((p) => p.status === "rejected")), null);
  const c = counts(DEMO_PROPOSALS);
  assert.equal(c.draft + c.accepted + c.rejected + c.done, DEMO_PROPOSALS.length);
});
