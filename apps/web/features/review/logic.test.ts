import { test } from "node:test";
import assert from "node:assert/strict";
import {
  KIND_FILTERS, assetEvidence, itemSubtitle, itemTitle, kindOf, manualEvidence, ageLabel, confidenceLabel, confirmBlock, highlightSegments, isTypingTarget, moveSelection, nextAfterRemoval, sourceDomain, quoteTerms, removeOptimistic, safeHttpUrl, sourceUrl, supportingQuote,
} from "./logic";
import { scanEvidence } from "./logic";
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
  assert.deepEqual(next.map((x) => x.id), items.filter((_, i) => i !== 1).map((x) => x.id));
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
  assert.deepEqual(mockReview.pending(db, "lifecycle").map((x) => x.id), ["rv-0002", "rv-0003"]);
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

// ---- every kind of proposal (brief 69) ----------------------------------------------------

const all = seedReview();
const asset = all.find((x) => x.kind === "asset" && x.verified)!;
const manual = all.find((x) => x.kind === "manual_part" && x.missing_fields?.length)!;
const ruleRow = all.find((x) => x.kind === "manual_part" && x.origin === "rule")!;

test("filter chips cover every kind with plain labels", () => {
  assert.deepEqual(KIND_FILTERS.map((k) => [k.key, k.label]), [
    ["all", "All"], ["lifecycle", "Lifecycle"], ["asset", "Assets"], ["manual_part", "Manual parts"], ["fault_code", "Fault codes"]]);
});

test("kindOf falls back to source and target when the API sends no kind", () => {
  assert.equal(kindOf(verified), "lifecycle");
  assert.equal(kindOf({ ...asset, kind: undefined as never }), "asset");
  assert.equal(kindOf({ ...manual, kind: undefined as never }), "manual_part");
  assert.equal(kindOf({ ...verified, kind: undefined as never, source_kind: "chat", target_table: "device" }), "other");
});

test("titles name what is proposed for each kind", () => {
  assert.equal(itemTitle(verified), "1756-L61");
  assert.equal(itemTitle(asset), "PMP-0042");
  assert.equal(itemSubtitle(asset), "Atlas Copco GA 37 · compressor");
  assert.equal(itemTitle(manual), "LS-4471");
  assert.match(itemSubtitle(manual)!, /page 7/);
});

test("asset evidence is the register row; manual evidence is the page and quoted line", () => {
  assert.deepEqual(assetEvidence(asset), { file: "assets-bedford.csv", row: 12, text: "PMP-0042 | AIR COMPRESSOR ATLAS GA37 | Utilities | crit A" });
  const m = manualEvidence(manual);
  assert.equal(m.page, 7);
  assert.equal(m.line, 14);
  assert.match(m.quote!, /LS-4471/);
  assert.ok(m.machineId);
  assert.equal(manualEvidence({ ...manual, evidence: [] }).quote, null);
});

test("quote terms highlight what backs each kind", () => {
  assert.ok(quoteTerms(asset).includes("PMP-0042"));
  assert.ok(quoteTerms(manual).includes("LS-4471"));
});

test("missing fields block confirm until the reviewer names them", () => {
  assert.match(confirmBlock(manual)!, /Name the manufacturer/);
  assert.equal(confirmBlock(manual, { manufacturer: "Keyence" }), null);
  assert.match(confirmBlock(manual, { manufacturer: "  " })!, /manufacturer/);
  assert.equal(confirmBlock(asset), null);
  const failed = all.find((x) => x.kind === "asset" && !x.verified)!;
  assert.match(confirmBlock(failed)!, /Failed verification: no asset register row text on file/);
});

test("rule-read manual rows keep their own trust label", () => {
  assert.equal(ruleRow.label, "Read from parts table · needs review");
  assert.ok(all.filter((x) => x.origin === "ai").every((x) => x.label === "AI suggestion · needs review"));
});

test("mock queue filters and counts by kind and confirms each kind behind the same gates", () => {
  const db = { items: seedReview() };
  const counts = mockReview.counts(db);
  assert.equal(counts.all, db.items.length);
  assert.equal(counts.all, counts.lifecycle + counts.asset + counts.manual_part);
  assert.ok(mockReview.pending(db, "asset").every((x) => x.kind === "asset"));
  assert.throws(() => mockReview.confirm(db, manual.id), /missing required fields: manufacturer/);
  const r = mockReview.confirm(db, manual.id, { manufacturer: "Keyence" });
  assert.equal(r.kind, "manual_part");
  assert.ok(r.catalog_part_id);
  const a = mockReview.confirm(db, asset.id);
  assert.equal(a.machine_id, asset.payload.machine_id);
  assert.equal(mockReview.counts(db).all, counts.all - 2);
  assert.throws(() => mockReview.confirm(db, verified.id, { manufacturer: "Siemens" }), /confirmed as proposed/);
});

const item = (png: unknown, sure: number) => ({ payload: { from_scan: true, ocr_confidence: sure }, evidence: [{ id: "1", kind: "image_region", locator: { png } }] }) as unknown as Parameters<typeof scanEvidence>[0];

test("shows the picture of the place and says when it was hard to read", () => {
  assert.deepEqual(scanEvidence(item("aGk=", 0.4)), { picture: "data:image/png;base64,aGk=", hardToRead: true });
  assert.deepEqual(scanEvidence(item("\"><script>", 0.99)), { picture: null, hardToRead: false });
  assert.equal(scanEvidence({ payload: {}, evidence: [] } as unknown as Parameters<typeof scanEvidence>[0]), null);
});
