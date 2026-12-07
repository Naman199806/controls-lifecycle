import { test } from "node:test";
import assert from "node:assert/strict";
import { currentStatus, mockProfile, pendingSuggestions, sortFacts, type LifecycleFact } from "./lifecycle-facts";

const f = (id: string, kind: LifecycleFact["kind"], status: LifecycleFact["status"], effective: string | null, checked = "2026-01-01"): LifecycleFact =>
  ({ id, kind, status, effective_date: effective, checked_at: checked, source_title: "t", source_url: "https://example.com" });

test("status comes from the newest confirmed fact", () => {
  const facts = [f("a", "confirmed", "active_mature", "2017-01-01"), f("b", "confirmed", "discontinued", "2025-06-30")];
  assert.equal(currentStatus(facts), "discontinued");
});

test("AI suggestions never set the status", () => {
  assert.equal(currentStatus([f("x", "ai_suggestion", "discontinued", null, "2026-12-01")]), "unknown");
  const mixed = [f("a", "confirmed", "active", "2024-01-01"), f("x", "ai_suggestion", "discontinued", null, "2026-12-01")];
  assert.equal(currentStatus(mixed), "active");
  assert.equal(pendingSuggestions(mixed), 1);
});

test("facts sort newest first, by effective date then checked date", () => {
  const facts = [f("old", "confirmed", "active", "2016-01-01"), f("new", "confirmed", "end_of_life", "2022-12-31"), f("ai", "ai_suggestion", "active", null, "2026-12-02")];
  assert.deepEqual(sortFacts(facts).map((x) => x.id), ["ai", "new", "old"]);
});

test("demo profiles: series suffix ignored, unknown parts are empty, every fact has a source and check date", () => {
  assert.equal(currentStatus(mockProfile("1756-L61").facts), "discontinued");
  assert.deepEqual(mockProfile("1756-ENBT/A"), mockProfile("1756-ENBT"));
  assert.deepEqual(mockProfile("NOPE-1"), { description: null, facts: [] });
  for (const c of ["1756-L61", "1756-ENBT", "1756-IB16", "1756-OB16E", "20G1ANC022JN0NNNNN"]) {
    for (const x of mockProfile(c).facts) {
      assert.match(x.source_url, /^https:\/\//);
      assert.match(x.checked_at, /^\d{4}-\d{2}-\d{2}$/);
      assert.ok(x.synthetic);
      if (x.kind === "ai_suggestion") assert.ok(x.confidence != null);
    }
  }
});
