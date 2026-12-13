import { test } from "node:test";
import assert from "node:assert/strict";
import { computeImpact } from "./logic";
import { DEMO_IMPACT, DEMO_IMPACT_STOPS } from "./demo";
import { answerSentence, buildResultsView } from "./results-view";

const view = () => buildResultsView({ planId: "p", plantName: "Plant", lineName: "Filler line 1", sample: true, result: DEMO_IMPACT, stops: DEMO_IMPACT_STOPS });

test("the answer is one sentence from impact-1 only", () => {
  const r = DEMO_IMPACT, diff = Math.round(r.recovered_minutes_per_month ?? 0);
  const pct = Math.round((diff / r.baseline.downtime_minutes_per_month) * 100);
  assert.equal(answerSentence(r, "Filler line 1"), `Filler line 1 lost ${diff} fewer minutes in the pilot than in the 30 days before (${pct}% less).`);
});

test("too few stops: the answer is the rule's own message, no number", () => {
  const few = computeImpact({ baseline: ["2026-10-03", "2026-11-01"], pilot: ["2026-11-02", "2026-12-01"], stops: DEMO_IMPACT_STOPS.slice(0, 5) });
  assert.equal(answerSentence(few, "L"), few.message);
});

test("the per-day series covers both windows and adds up to the rule's totals", () => {
  const v = view(), r = DEMO_IMPACT;
  assert.equal(v.days.length, r.baseline.days + r.pilot.days);
  const sum = (w: string) => v.days.filter((d) => d.window === w).reduce((a, d) => a + d.minutes, 0);
  assert.ok(Math.abs(sum("baseline") - r.baseline.downtime_minutes) < 0.5);
  assert.ok(Math.abs(sum("pilot") - r.pilot.downtime_minutes) < 0.5);
  assert.equal(v.stops.length, r.baseline.stops + r.pilot.stops);
  assert.equal(v.pilot_start, r.pilot.start);
});

import { buildResultsPdf, resultsPdfLines } from "./results-pdf";

test("the sample PDF is one valid page with the answer, every check and Sample data", () => {
  const v = view();
  const bytes = buildResultsPdf(v, [{ label: "MTTR down 20%", target: "20 %", found: "25", confirmed: "Met" }], "Free 30-day pilot");
  const s = Buffer.from(bytes).toString("latin1");
  assert.ok(s.startsWith("%PDF-1.4") && s.trimEnd().endsWith("%%EOF"));
  assert.equal((s.match(/\/Type \/Page /g) ?? []).length, 1);
  const text = resultsPdfLines(v, [], "d").map((l) => l.text).join("\n");
  assert.ok(text.includes("Sample data") && text.includes(v.answer.slice(0, 40)) && text.includes("Is this fair?"));
  for (const c of v.impact.checks) assert.ok(text.includes(c.message.slice(0, 30)));
  const startxref = Number(/startxref\n(\d+)/.exec(s)![1]);
  assert.ok(s.slice(startxref).startsWith("xref"));
});
