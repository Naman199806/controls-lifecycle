import { test } from "node:test";
import assert from "node:assert/strict";
import { ruleVerdictKey, ruleVerdictText } from "./rule-verdict";

const cite = [{ rule_id: "R1", source_note: "n", source_url: "https://example.com", synthetic: true }];

test("compatible is shown only for a cited rule-engine verdict", () => {
  assert.equal(ruleVerdictText({ result: "compatible", citations: cite }), "Rule verdict: Compatible");
  assert.equal(ruleVerdictKey({ result: "compatible", citations: [] }), "needs_review");
  assert.equal(ruleVerdictKey({ result: "compatible" } as never), "needs_review");
});

test("missing or unknown results default to needs review", () => {
  assert.equal(ruleVerdictText(null), "Rule verdict: Needs review");
  assert.equal(ruleVerdictKey(undefined), "needs_review");
  assert.equal(ruleVerdictKey({ result: "maybe" as never, citations: cite }), "needs_review");
});

test("not compatible stays not compatible, cited or not", () => {
  assert.equal(ruleVerdictKey({ result: "not_compatible", citations: [] }), "not_compatible");
  assert.equal(ruleVerdictText({ result: "not_compatible", citations: cite }), "Rule verdict: Not compatible");
});
