import { test } from "node:test";
import assert from "node:assert/strict";
import { chipState, leadWeeks, reserveHref } from "./part-chip-logic";
import type { PartAvailabilityItem } from "../../features/parts/types";

function item(over: Partial<PartAvailabilityItem> = {}): PartAvailabilityItem {
  return {
    catalog_number: "1756-IB16", base_catalog_number: "1756-IB16", series: null, on_shelf: [], on_shelf_total: 0,
    other_plants: [], other_series_on_shelf: 0, installed_on: [], installed_total: 0,
    lifecycle: { status: "active", label: "Active", source_url: null, checked_on: null, last_time_buy: null, manufacturer: null },
    spare_policy: null, lead_time: null, summary: "", other_plants_summary: null, ...over,
  };
}
const shelf = (qty: number, bin: string | null, name = "Main crib") =>
  ({ storeroom_id: "s1", storeroom_name: name, plant_id: "p", plant_name: "Akron", bin, quantity: qty, min_qty: null });

test("in stock: count and bin", () => {
  const s = chipState(item({ on_shelf: [shelf(3, "B12")], on_shelf_total: 3 }));
  assert.equal(s.text, "3 on shelf · B12");
  assert.equal(s.tone, "success");
  assert.equal(s.state, "in_stock");
});

test("in stock without a bin names the storeroom", () => {
  assert.equal(chipState(item({ on_shelf: [shelf(1, null)], on_shelf_total: 1 })).text, "1 on shelf · Main crib");
});

test("none on the shelf: lead time in weeks, or said unknown", () => {
  const s = chipState(item({ lead_time: { days: 40, source: "Supplier quote" } }));
  assert.equal(s.text, "0 on shelf · lead time 6 wk");
  assert.equal(s.tone, "danger");
  assert.equal(chipState(item()).text, "0 on shelf · lead time unknown");
});

test("discontinued: alternate in stock, not in stock, or own stock", () => {
  const disc = { status: "discontinued" as const, label: "Discontinued", source_url: "https://x", checked_on: null, last_time_buy: null, manufacturer: null };
  const alt = item({ catalog_number: "1756-IB16D", on_shelf: [shelf(2, "C1")], on_shelf_total: 2 });
  const s = chipState(item({ lifecycle: disc }), alt);
  assert.equal(s.text, "discontinued · alternate in stock");
  assert.equal(s.state, "discontinued");
  assert.equal(s.tone, "info");
  assert.equal(chipState(item({ lifecycle: disc }), item()).text, "discontinued · alternate not in stock");
  assert.equal(chipState(item({ lifecycle: disc })).text, "discontinued · 0 on shelf");
  assert.equal(chipState(item({ lifecycle: disc, on_shelf: [shelf(1, "A1")], on_shelf_total: 1 })).text, "discontinued · 1 on shelf · A1");
});

test("lead weeks round up", () => {
  assert.equal(leadWeeks(1), 1);
  assert.equal(leadWeeks(7), 1);
  assert.equal(leadWeeks(8), 2);
  assert.equal(leadWeeks(0), 0);
});

test("reserve link opens the spares page for the part", () => {
  assert.equal(reserveHref("1756-IB16/A", "plant-akron"), "/spares?plant=plant-akron&catalog=1756-IB16%2FA&reserve=1");
  assert.equal(reserveHref("X", null), "/spares?catalog=X&reserve=1");
});
