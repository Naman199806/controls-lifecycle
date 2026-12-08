import { test } from "node:test";
import assert from "node:assert/strict";
import { copiaVersionFor, mayComeFromCopia, partnerReviewTargets } from "./logic";
import { MOCK_ITEM_ID, mockPartners, seedPartners } from "./mock-partners";
import type { Connection } from "./types";

const v = (id: string, source: "upload" | "collector" | "sync", imported_at: string) => ({ id, source, imported_at });

test("only versions a partner sync imported can come from Copia", () => {
  assert.equal(mayComeFromCopia(v("a", "sync", "2026-12-01T00:00:00Z")), true);
  assert.equal(mayComeFromCopia(v("a", "upload", "2026-12-01T00:00:00Z")), false);
  assert.equal(mayComeFromCopia(v("a", "collector", "2026-12-01T00:00:00Z")), false);
});

test("a rung citation points at the machine's newest synced version", () => {
  assert.equal(copiaVersionFor([]), null);
  assert.equal(copiaVersionFor([v("u", "upload", "2026-12-05T00:00:00Z")]), null);
  assert.equal(copiaVersionFor([
    v("old", "sync", "2026-11-01T00:00:00Z"), v("new", "sync", "2026-12-01T00:00:00Z"), v("up", "upload", "2026-12-06T00:00:00Z"),
  ]), "new");
});

test("/review shows partners that are connected and have something waiting, Copia first", () => {
  const db = seedPartners();
  const page = mockPartners.page(db);
  const got = partnerReviewTargets(page.items);
  assert.deepEqual(got.map((c) => c.partner), ["copia", "sparetech"]);
  const off: Connection[] = page.items.map((c) => ({ ...c, status: "disconnected" as const }));
  assert.deepEqual(partnerReviewTargets(off), []);
  const none: Connection[] = page.items.map((c) => ({ ...c, waiting_for_review: 0 }));
  assert.deepEqual(partnerReviewTargets(none), []);
});

test("SPARETECH facts by catalog number (spares and risk views) match normalised catalog numbers", () => {
  const db = seedPartners();
  const got = mockPartners.factsForCatalog(db, " 6es7214-1ag40-0xb0 ");
  assert.equal(got.length, 1);
  assert.equal(got[0].storeroom_item_id, MOCK_ITEM_ID);
  assert.deepEqual(mockPartners.factsForCatalog(db, "1756-L61/B"), []);
});
