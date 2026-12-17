import { test } from "node:test";
import assert from "node:assert/strict";
import { DEMO_LINE_KPIS } from "../kpis/demo-data";
import { DEMO_PROPOSALS } from "../proposals/demo-data";
import { topImprovement, weekStory } from "./story";

test("top improvement: accepted first, then shortest payback; rejected and done never", () => {
  const top = topImprovement(DEMO_PROPOSALS)!;
  assert.equal(top.status, "accepted");
  const drafts = DEMO_PROPOSALS.filter((p) => p.status !== "accepted");
  const t2 = topImprovement(drafts)!;
  assert.equal(t2.status, "draft");
  for (const p of drafts.filter((x) => x.status === "draft")) {
    assert.ok((t2.payback.payback_months?.low ?? Infinity) <= (p.payback.payback_months?.low ?? Infinity));
  }
  assert.equal(topImprovement(DEMO_PROPOSALS.filter((p) => p.status === "rejected")), null);
});

test("week story: three parts, every fact cites its rule source, numbers from the inputs", () => {
  const story = weekStory({ week: DEMO_LINE_KPIS, cost: { cost: 12000, costedMinutes: 10, totalMinutes: 10 }, downtimeMinutes: 438,
    proposal: topImprovement(DEMO_PROPOSALS), openIncidents: 2 });
  assert.deepEqual(story.map((p) => p.heading), ["What happened", "Why", "What we are doing"]);
  for (const part of story) for (const f of part.facts) assert.ok(f.source.length > 0, f.text);
  const text = story.flatMap((p) => p.facts.map((f) => f.text)).join(" ");
  assert.match(text, /438 min unplanned, costing about \$12,000/);
  assert.match(text, new RegExp(DEMO_LINE_KPIS.pareto_reason[0].reason_text ?? DEMO_LINE_KPIS.pareto_reason[0].label));
  assert.match(text, /2 incidents are open/);
  assert.ok(story[2].facts[0].text.startsWith("In progress: "));
});

test("week story with no data says nothing rather than guess", () => {
  const story = weekStory({ week: null, cost: null, downtimeMinutes: null, proposal: null, openIncidents: null });
  assert.equal(story.flatMap((p) => p.facts).length, 0);
});
