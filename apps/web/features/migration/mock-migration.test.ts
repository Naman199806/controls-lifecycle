import { test } from "node:test";
import assert from "node:assert/strict";
import type { Device, RankedOption } from "../../lib/types";
import { citationMap, mockMigrationPlan, parseCandidates, sortRanked, successorsFor } from "./mock-migration";

const enbt = { name: "ENET1", catalog_number: "1756-ENBT", vendor: "Rockwell Automation", firmware: "6.1" } as Device;

const opt = (candidate: string, result: RankedOption["verdict"]["result"], spares = 0): RankedOption =>
  ({ candidate, spares, program_refs: [], verdict: { result, citations: [], rule_ids: [], reasons: [] } });

test("successors prefill known migrations and nothing for unknown parts", () => {
  assert.deepEqual(successorsFor("1756-ENBT/A"), ["1756-EN2T"]);
  assert.deepEqual(successorsFor("NOPE-1"), []);
});

test("candidate input splits on commas and newlines, dedupes, drops blanks", () => {
  assert.deepEqual(parseCandidates(" 1756-EN2T, 1756-EN2TR\n1756-EN2T ,, "), ["1756-EN2T", "1756-EN2TR"]);
});

test("fallback ranking: compatible > needs review > not compatible, then most spares", () => {
  const r = sortRanked([opt("a", "not_compatible", 9), opt("b", "needs_review", 1), opt("c", "compatible", 0), opt("d", "needs_review", 5)]);
  assert.deepEqual(r.map((x) => x.candidate), ["c", "d", "b", "a"]);
});

test("mock plan ranks every candidate, cites rules, and never claims safety in the text", () => {
  const res = mockMigrationPlan({ installed: enbt, candidates: [{ catalog_number: "1756-L83E" }, { catalog_number: "1756-ENBT" }] });
  assert.equal(res.ranked.length, 2);
  assert.equal(res.ranked[0].candidate, "1756-ENBT");
  const cites = citationMap(res.ranked);
  assert.ok(cites.size > 0);
  for (const id of cites.keys()) assert.ok(res.plan_markdown.includes(id), `plan cites ${id}`);
  assert.doesNotMatch(res.plan_markdown, /safe to install|is compatible/i);
});
