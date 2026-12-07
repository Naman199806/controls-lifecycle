import { test } from "node:test";
import assert from "node:assert/strict";
import type { RankedOption } from "../../lib/types";
import { effortFor, planSteps, riskFor } from "./plan-steps";

const cite = [{ rule_id: "R1", source_note: "n", source_url: "https://example.com", synthetic: true }];
const opt = (candidate: string, result: RankedOption["verdict"]["result"], spares = 0, refs = 0, cited = true): RankedOption =>
  ({ candidate, spares, program_refs: Array.from({ length: refs }, () => ({})), verdict: { result, citations: cited ? cite : [], rule_ids: [], reasons: [] } });

test("risk follows the rule verdict; uncited compatible is medium (needs review)", () => {
  assert.equal(riskFor(opt("a", "compatible")), "low");
  assert.equal(riskFor(opt("a", "compatible", 0, 0, false)), "medium");
  assert.equal(riskFor(opt("a", "needs_review")), "medium");
  assert.equal(riskFor(opt("a", "not_compatible")), "high");
});

test("effort grows with program references and with a different part", () => {
  assert.equal(effortFor(0, true), "low");
  assert.equal(effortFor(0, false), "medium");
  assert.equal(effortFor(3, true), "medium");
  assert.equal(effortFor(9, true), "high");
});

test("steps use the best candidate that is not ruled out", () => {
  const s = planSteps("1756-ENBT", [opt("1756-XX", "not_compatible", 5), opt("1756-EN2T", "needs_review", 2, 3)]);
  assert.equal(s[0].title, "Back up the controller project");
  assert.ok(s.slice(1).every((x) => x.candidate === "1756-EN2T"));
  assert.equal(s[2].title, "Update 3 program references");
  assert.equal(s[1].effort, "low");
});

test("when every candidate fails the rules, the plan says so instead of picking one", () => {
  const s = planSteps("1756-ENBT", [opt("1756-XX", "not_compatible")]);
  assert.equal(s.length, 2);
  assert.equal(s[1].risk, "high");
  assert.ok(s.every((x) => !x.candidate));
});

test("markdown export keeps rule verdicts and labels the AI part", async () => {
  const { planMarkdown } = await import("./plan-steps");
  const ranked = [opt("1756-EN2T", "compatible", 1)];
  const md = planMarkdown("1756-ENBT", ranked, planSteps("1756-ENBT", ranked), "Some AI text");
  assert.match(md, /^# Migration plan for 1756-ENBT/);
  assert.match(md, /1756-EN2T: Rule verdict: Compatible \(R1\)/);
  assert.match(md, /1\. \*\*Back up the controller project\*\* \(effort Low, risk Low\)/);
  assert.match(md, /## Plan notes \(AI suggestion, needs review\)\n\nSome AI text/);
  assert.doesNotMatch(planMarkdown("x", ranked, [], null), /AI suggestion/);
});
