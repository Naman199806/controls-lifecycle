import { test } from "node:test";
import assert from "node:assert/strict";
import { cardLead, cardLifecycle, chipShowsLead, stockOnly } from "./part-facts";
import type { PartAvailabilityItem } from "./types";

/** The card seen in Find a part (brief 162): 0 on the shelf, no confirmed lifecycle record, 10-day lead time. */
const SEEN: PartAvailabilityItem = {
  catalog_number: "XS612B1PAL2", base_catalog_number: "XS612B1PAL2", series: null,
  on_shelf: [], on_shelf_total: 0, other_plants: [], other_series_on_shelf: 0, installed_on: [], installed_total: 0,
  lifecycle: { status: "unknown", label: "Unknown", source_url: null, checked_on: null, last_time_buy: null, manufacturer: null },
  spare_policy: null,
  lead_time: { days: 10, source: "https://vendor.example/xs612.pdf" },
  summary: "None in stock: 10-day lead time",
  other_plants_summary: null,
};
const MATCH = { lifecycle_status: "Active", lifecycle_from: "datasheet" as const, lead_time_days: 10, source: "https://vendor.example/xs612-spec.pdf" };

test("the seen card: one lifecycle status (Unconfirmed, not Active) and one lead time with its source", () => {
  const lc = cardLifecycle(MATCH, SEEN);
  assert.equal(lc.label, "Unconfirmed");
  assert.equal(lc.status, "unknown");
  assert.equal(lc.confirmed, false);
  assert.match(lc.title, /datasheet says Active/);
  assert.match(lc.title, /no confirmed/i);

  const lead = cardLead(MATCH, SEEN);
  assert.deepEqual(lead && { text: lead.text, source: lead.source }, { text: "10 days", source: "https://vendor.example/xs612.pdf" });
  assert.match(lead!.title, /xs612\.pdf/);

  // the stock line no longer repeats the lead time
  assert.equal(stockOnly(SEEN), "None in stock");
});

test("the most specific lead time wins: the part's availability record over the spec sheet", () => {
  const lead = cardLead({ ...MATCH, lead_time_days: 21 }, SEEN)!;
  assert.equal(lead.days, 10);
  assert.equal(cardLead(MATCH, { ...SEEN, lead_time: null })!.source, MATCH.source);
  assert.equal(cardLead(MATCH, null)!.text, "10 days");
  assert.equal(cardLead({ ...MATCH, lead_time_days: null }, null), null);
  assert.equal(cardLead({ ...MATCH, lead_time_days: 1 }, null)!.text, "1 day");
  assert.equal(cardLead({ ...MATCH, lead_time_days: 0 }, null)!.text, "In stock at distributor");
});

test("a confirmed record decides the status, and says where it comes from", () => {
  const confirmed = { ...SEEN, lifecycle: { ...SEEN.lifecycle, status: "active_mature" as const, label: "Active Mature", source_url: "https://vendor.example/notice" } };
  const lc = cardLifecycle(MATCH, confirmed);
  assert.deepEqual([lc.status, lc.label, lc.confirmed], ["active_mature", "Active Mature", true]);
  assert.match(lc.title, /vendor\.example\/notice/);
  // the plant's own record from the match counts as confirmed
  const plant = cardLifecycle({ ...MATCH, lifecycle_status: "Discontinued", lifecycle_from: "plant record" }, null);
  assert.deepEqual([plant.status, plant.label, plant.confirmed], ["discontinued", "Discontinued", true]);
  // availability still loading, datasheet only: Unconfirmed
  assert.equal(cardLifecycle(MATCH, null).label, "Unconfirmed");
});

test("stock words: counts kept, lead time left to the card", () => {
  assert.equal(stockOnly({ ...SEEN, on_shelf_total: 3, summary: "3 in Storeroom A (bin 12)" }), "3 in Storeroom A (bin 12)");
  assert.equal(stockOnly({ ...SEEN, summary: "None in stock: lead time not known" }), "None in stock");
});

test("the chip says the lead time when nothing is on the shelf, so the card shows it there only", () => {
  assert.equal(chipShowsLead(SEEN), true);
  assert.equal(chipShowsLead({ ...SEEN, lead_time: null }), true, "'lead time unknown' is still the chip's answer");
  assert.equal(chipShowsLead({ ...SEEN, on_shelf_total: 2 }), false);
  assert.equal(chipShowsLead({ ...SEEN, lifecycle: { ...SEEN.lifecycle, status: "discontinued" } }), false);
  assert.equal(chipShowsLead(null), false);
});
