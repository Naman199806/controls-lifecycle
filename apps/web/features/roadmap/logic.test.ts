import { test } from "node:test";
import assert from "node:assert/strict";
import { DEMO_COMPARE, DEMO_LINE_ROADMAPS, DEMO_PLANT_ROADMAP } from "./demo-data";
import {
  bars, decisionActions, formFromScenario, formatMoney, formatRange, linePoints, parseBudgets, placeOf, primaryScenario,
  riskDropText, scenarioBody, scenarioExportPath, ticks, verdictTone,
} from "./logic";

test("money and ranges read plainly", () => {
  assert.equal(formatMoney(83350), "83,350");
  assert.equal(formatMoney(null), "—");
  assert.equal(formatRange({ low: 19250, high: 23250 }), "19,250 – 23,250");
  assert.equal(formatRange({ low: 16, high: 16 }, "h"), "16 h");
  assert.equal(formatRange(null), "—");
});

test("budgets: one for every year or one per year", () => {
  assert.deepEqual(parseBudgets("30000", 3), { budgets: [30000, 30000, 30000] });
  assert.deepEqual(parseBudgets("60000, 55000; 10000", 3), { budgets: [60000, 55000, 10000] });
  assert.ok("error" in parseBudgets("1, 2", 3));
  assert.ok("error" in parseBudgets("-5", 1));
  assert.ok("error" in parseBudgets("", 1));
});

test("scenario form validates and round-trips", () => {
  const line = DEMO_LINE_ROADMAPS["line-a1"];
  const s = line.scenarios[1];
  const form = formFromScenario(s);
  const out = scenarioBody(form);
  assert.ok("body" in out);
  if ("body" in out) {
    assert.deepEqual(out.body.budgets, s.inputs.budgets);
    assert.deepEqual(out.body.must_do, s.inputs.must_do);
  }
  assert.ok("error" in scenarioBody({ ...form, name: " " }));
  assert.ok("error" in scenarioBody({ ...form, excluded: [...form.mustDo] }));
  assert.ok("error" in scenarioBody({ ...form, years: 11 }));
});

test("decisions mirror the store: approve/reject a draft, withdraw a decided one", () => {
  assert.deepEqual(decisionActions("draft").map((a) => a.decision), ["approved", "rejected"]);
  assert.ok(decisionActions("draft").find((a) => a.decision === "rejected")?.needsNote);
  assert.deepEqual(decisionActions("approved").map((a) => a.decision), ["withdrawn"]);
  assert.deepEqual(decisionActions("rejected").map((a) => a.decision), ["withdrawn"]);
});

test("the demo data comes from the rules: approved scenario first, every package placed", () => {
  const line = DEMO_LINE_ROADMAPS["line-a1"];
  const main = primaryScenario(line.scenarios);
  assert.equal(main?.status, "approved");
  for (const p of line.packages.packages) {
    const at = placeOf(main!.plan, p.key);
    assert.ok(at.kind === "year" || at.kind === "unfunded" || at.kind === "needs_estimate", p.label);
    assert.ok(p.risk_before >= p.risk_after);
  }
  assert.equal(main!.plan.risk_curve[0].risk, line.packages.risk_now);
  assert.ok(main!.summary && main!.summary_cites.length > 0);
  assert.equal(DEMO_COMPARE.rows.length, 2);
  assert.equal(DEMO_PLANT_ROADMAP.rollup.risk_now,
    DEMO_PLANT_ROADMAP.rollup.lines.reduce((n, l) => n + l.risk_now, 0));
  assert.match(riskDropText(main!.plan), /→ \d+ points \(\d+% lower\)/);
});

test("chart geometry starts at zero and fills the box", () => {
  const pts = linePoints([{ label: "Now", value: 400 }, { label: "2027", value: 200 }, { label: "2028", value: 0 }], 300, 100);
  assert.deepEqual(pts.map((p) => [p.x, p.y]), [[0, 0], [150, 50], [300, 100]]);
  const b = bars([{ label: "2027", value: 10 }, { label: "2028", value: 5 }], 200, 100, 0.5);
  assert.deepEqual(b.map((x) => [x.x, x.y, x.width, x.height]), [[25, 0, 50, 100], [125, 50, 50, 50]]);
  assert.deepEqual(ticks(460), [0, 200, 400, 600]);
  assert.deepEqual(ticks(0), [0]);
});

test("verdict tones and export paths", () => {
  assert.equal(verdictTone("compatible"), "success");
  assert.equal(verdictTone("not_compatible"), "danger");
  assert.equal(verdictTone("needs_review"), "info");
  assert.equal(scenarioExportPath("a b", "pdf"), "/roadmap-scenarios/a%20b/export?format=pdf");
});
