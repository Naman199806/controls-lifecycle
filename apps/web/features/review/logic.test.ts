import { test } from "node:test";
import assert from "node:assert/strict";
import {
  confidenceLabel, confirmBlock, highlightSegments, quoteTerms, removeOptimistic, safeHttpUrl, sourceUrl, supportingQuote,
} from "./logic";
import { mockReview, seedReview } from "./mock-review";

const [verified, , , unverified] = seedReview();

test("verified proposed items can be confirmed; unverified and decided ones cannot", () => {
  assert.equal(confirmBlock(verified), null);
  assert.match(confirmBlock(unverified)!, /Failed verification: supporting quote not found/);
  assert.match(confirmBlock({ ...verified, status: "rejected" })!, /already rejected/);
});

test("safeHttpUrl only allows http and https", () => {
  assert.equal(safeHttpUrl("https://example.com/a"), "https://example.com/a");
  assert.equal(safeHttpUrl("javascript:alert(1)"), null);
  assert.equal(safeHttpUrl("not a url"), null);
  assert.equal(safeHttpUrl(null), null);
});

test("source url and quote come from the payload, falling back to evidence", () => {
  assert.equal(sourceUrl(verified), "https://example.com/lifecycle/1756-l61");
  const bare = { ...verified, payload: {} };
  assert.equal(sourceUrl(bare), "https://example.com/lifecycle/1756-l61");
  assert.match(supportingQuote(bare)!, /1756-L61 controller is discontinued/);
});

test("highlightSegments marks catalog number and status, case-insensitive", () => {
  const segs = highlightSegments(supportingQuote(verified)!, quoteTerms(verified));
  assert.deepEqual(segs.filter((s) => s.hit).map((s) => s.text), ["1756-L61", "discontinued", "1756-L81E"]);
  assert.equal(segs.map((s) => s.text).join(""), supportingQuote(verified));
  assert.deepEqual(highlightSegments("End of Life now", ["end of life"]), [{ text: "End of Life", hit: true }, { text: " now", hit: false }]);
  assert.deepEqual(highlightSegments("plain", []), [{ text: "plain", hit: false }]);
  assert.deepEqual(highlightSegments("a (b) c", ["(b)"]).filter((s) => s.hit).map((s) => s.text), ["(b)"]);
});

test("confidenceLabel buckets", () => {
  assert.deepEqual(confidenceLabel(0.93), { pct: "93%", level: "high" });
  assert.equal(confidenceLabel(0.6).level, "medium");
  assert.equal(confidenceLabel(0.2).level, "low");
});

test("removeOptimistic removes and rollback restores at the original position", () => {
  const items = seedReview();
  const { next, rollback } = removeOptimistic(items, items[1].id);
  assert.deepEqual(next.map((x) => x.id), [items[0].id, items[2].id, items[3].id]);
  assert.deepEqual(rollback(next).map((x) => x.id), items.map((x) => x.id));
  assert.equal(rollback(items).length, items.length, "no duplicate when already present");
});

test("mock queue enforces the same gates as the API", () => {
  const db = { items: seedReview() };
  assert.throws(() => mockReview.confirm(db, unverified.id), /can only be rejected/);
  assert.throws(() => mockReview.reject(db, verified.id, "  "), /reason is required/);
  const r = mockReview.confirm(db, verified.id);
  assert.equal(r.item.status, "confirmed");
  assert.throws(() => mockReview.confirm(db, verified.id), /already|not proposed/);
  mockReview.reject(db, unverified.id, "quote not on page");
  assert.deepEqual(mockReview.pending(db).map((x) => x.id), ["rv-0002", "rv-0003"]);
});
