import { test } from "node:test";
import assert from "node:assert/strict";
import {
  DEFAULT_FILTERS, applyFilters, countSpares, criticalityText, csvFilename, isFiltered, matchesFilters, migrationHref,
  sourceParts, sparesToCsv, splitReason,
} from "./logic";
import { seedRecommendations } from "./mock";

const data = seedRecommendations();
const items = data.items;
const cats = (xs: { catalog_number: string }[]) => xs.map((x) => x.catalog_number);

test("priority filters: needs buying, a band, all", () => {
  assert.equal(applyFilters(items, DEFAULT_FILTERS).length, items.length);
  assert.ok(applyFilters(items, { ...DEFAULT_FILTERS, priority: "short" }).every((r) => r.shortfall > 0));
  assert.deepEqual(cats(applyFilters(items, { ...DEFAULT_FILTERS, priority: "critical" })), ["1756-IB16/A", "1756-L61/B"]);
  assert.deepEqual(cats(applyFilters(items, { ...DEFAULT_FILTERS, priority: "covered" })), ["1769-L33ER/A", "2711P-T10C21D8S"]);
});

test("lifecycle filter, including End of life or Discontinued", () => {
  assert.deepEqual(cats(applyFilters(items, { ...DEFAULT_FILTERS, lifecycle: "at_risk" })),
    ["1756-IB16/A", "1756-L61/B", "6ES7315-2EH14-0AB0"]);
  assert.deepEqual(cats(applyFilters(items, { ...DEFAULT_FILTERS, lifecycle: "unknown" })), ["FX3U-32MR/ES"]);
});

test("search matches catalog number (ignoring separators), description and vendor", () => {
  const q = (query: string) => cats(applyFilters(items, { ...DEFAULT_FILTERS, query }));
  assert.deepEqual(q("1756-l61"), ["1756-L61/B"]);
  assert.deepEqual(q("1756L61"), ["1756-L61/B"]);
  assert.deepEqual(q("powerflex"), ["22F-D013N104"]);
  assert.deepEqual(q("siemens"), ["6ES7315-2EH14-0AB0"]);
  assert.deepEqual(q("zzz"), []);
});

test("isFiltered", () => {
  assert.equal(isFiltered(DEFAULT_FILTERS), false);
  assert.equal(isFiltered({ ...DEFAULT_FILTERS, query: "  " }), false);
  assert.equal(isFiltered({ ...DEFAULT_FILTERS, lifecycle: "discontinued" }), true);
  assert.equal(matchesFilters(items[0], { priority: "low", lifecycle: "all", query: "" }), false);
});

test("countSpares", () => {
  assert.deepEqual(countSpares(items), { toBuy: 7, unitsShort: 18, critical: 2, discontinued: 1, endOfLife: 2 });
  assert.equal(countSpares(items).unitsShort, data.totals.shortfall);
});

test("migrationHref only for parts that need a migration plan", () => {
  const l61 = items.find((r) => r.catalog_number === "1756-L61/B")!;
  assert.equal(migrationHref(l61), "/devices/dev-plc-filler-2?tab=migration");
  assert.equal(migrationHref(items[2]), null);
});

test("splitReason separates the citation; sourceParts finds URLs", () => {
  assert.deepEqual(splitReason("lifecycle status is discontinued: +2 (source: https://v.example/x; policy spares-1.0.0 lifecycle_add)"),
    { text: "lifecycle status is discontinued: +2", source: "https://v.example/x; policy spares-1.0.0 lifecycle_add" });
  assert.deepEqual(splitReason("no source here"), { text: "no source here", source: null });
  assert.deepEqual(sourceParts("https://v.example/x; policy spares-1.0.0"),
    [{ text: "https://v.example/x", url: true }, { text: "; policy spares-1.0.0", url: false }]);
  for (const r of items) for (const reason of r.reasons) assert.ok(splitReason(reason).source, reason);
});

test("CSV has the API's columns, neutralises formulas, and quotes", () => {
  const csv = sparesToCsv(data);
  const lines = csv.trimEnd().split("\r\n");
  assert.equal(lines[0], "priority,catalog_number,vendor,description,installed,machines,on_shelf,other_series_on_shelf,target,shortfall,lifecycle_status,last_time_buy,failures,action,reasons,policy_version,as_of");
  assert.equal(lines.length, items.length + 1);
  assert.match(lines[1], /^critical,1756-IB16\/A,Rockwell Automation,/);
  const evil = { ...items[0], catalog_number: "=HYPERLINK(\"x\")", description: "a, b" };
  const row = sparesToCsv(data, [evil]).split("\r\n")[1];
  assert.ok(row.includes(`"'=HYPERLINK(""x"")"`) && row.includes(`"a, b"`));
});

test("csvFilename and criticalityText", () => {
  assert.equal(csvFilename("Toledo (new site)", "2026-12-07"), "spares-toledo-new-site-2026-12-07.csv");
  assert.equal(csvFilename("***", "2026-12-07"), "spares-plant-2026-12-07.csv");
  assert.equal(criticalityText(null), "Not set");
  assert.equal(criticalityText(4), "4/5");
});

test("no advice names a substitute or says a part is compatible or safe", () => {
  for (const r of items) {
    const text = `${r.action} ${r.reasons.join(" ")}`;
    assert.doesNotMatch(text, /substitute|safe to install|\bcompatible\b/i);
  }
});
