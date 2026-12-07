import { test } from "node:test";
import assert from "node:assert/strict";
import {
  ageLabel, confidenceLabel, confirmBlock, highlightSegments, isTypingTarget, moveSelection, nextAfterRemoval, sourceDomain, quoteTerms, removeOptimistic, safeHttpUrl, sourceUrl, supportingQuote,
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

test("ageLabel is short and relative", () => {
  const now = Date.parse("2026-12-07T12:00:00Z");
  assert.equal(ageLabel("2026-12-07T11:59:40Z", now), "just now");
  assert.equal(ageLabel("2026-12-07T11:15:00Z", now), "45m");
  assert.equal(ageLabel("2026-12-07T07:00:00Z", now), "5h");
  assert.equal(ageLabel("2026-12-01T09:12:00Z", now), "6d");
  assert.equal(ageLabel("not a date", now), "");
});

test("sourceDomain shows the host of safe links only", () => {
  assert.equal(sourceDomain(verified), "example.com");
  assert.equal(sourceDomain({ ...verified, payload: { source_url: "javascript:alert(1)" }, evidence: [] }), null);
  assert.equal(sourceDomain({ ...verified, payload: {}, evidence: [] }), null);
});

test("moveSelection steps with j/k and clamps at the ends", () => {
  const ids = ["a", "b", "c"];
  assert.equal(moveSelection(ids, "a", 1), "b");
  assert.equal(moveSelection(ids, "c", 1), "c");
  assert.equal(moveSelection(ids, "a", -1), "a");
  assert.equal(moveSelection(ids, null, 1), "a");
  assert.equal(moveSelection(ids, "gone", -1), "a");
  assert.equal(moveSelection([], "a", 1), null);
});

test("nextAfterRemoval keeps the reviewer's place in the queue", () => {
  assert.equal(nextAfterRemoval(["a", "b", "c"], "b"), "c");
  assert.equal(nextAfterRemoval(["a", "b", "c"], "c"), "b");
  assert.equal(nextAfterRemoval(["a"], "a"), null);
  assert.equal(nextAfterRemoval(["a", "b"], "x"), "a");
});

test("isTypingTarget ignores shortcuts inside form fields", () => {
  assert.equal(isTypingTarget({ tagName: "TEXTAREA" }), true);
  assert.equal(isTypingTarget({ tagName: "input" }), true);
  assert.equal(isTypingTarget({ tagName: "DIV", isContentEditable: true }), true);
  assert.equal(isTypingTarget({ tagName: "BUTTON" }), false);
  assert.equal(isTypingTarget(null), false);
});
