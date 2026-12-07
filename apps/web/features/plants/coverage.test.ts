import { test } from "node:test";
import assert from "node:assert/strict";
import { summarizeCoverage } from "./coverage";

test("summarizeCoverage counts each match type and the covered share", () => {
  const s = summarizeCoverage([
    { match_type: "exact" }, { match_type: "exact" }, { match_type: "series_mismatch" }, { match_type: "no_spare" },
  ]);
  assert.deepEqual(s, { total: 4, exact: 2, series_mismatch: 1, no_spare: 1, coveredPct: 50 });
});

test("summarizeCoverage of nothing is zero, not NaN", () => {
  assert.deepEqual(summarizeCoverage([]), { total: 0, exact: 0, series_mismatch: 0, no_spare: 0, coveredPct: 0 });
});
