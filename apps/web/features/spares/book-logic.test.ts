import assert from "node:assert/strict";
import { describe, it } from "node:test";
import {
  available, coverageHeadline, display, isLow, lineCoverage, partKey, readTable, reorderCsv, reorderQty, reserveCheck,
  splitCatalog, splitReason, type LinePartIn, type StockLevelIn,
} from "./book-logic";

const expect = (v: unknown) => ({
  toBe: (a: unknown) => assert.equal(v, a),
  toEqual: (a: unknown) => assert.deepEqual(v, a),
  toContain: (s: string) => assert.ok(String(v).includes(s), `${String(v)} should contain ${s}`),
  toBeNull: () => assert.equal(v, null),
  toThrow: (re: RegExp) => assert.throws(v as () => void, re),
});

const lp = (cat: string, o: Partial<LinePartIn> = {}): LinePartIn => ({
  key: partKey(cat, null), catalog_number: cat, vendor: "Rockwell Automation", machine_name: "M1", qty_installed: 1,
  criticality: 3, lifecycle_status: "active", lifecycle_source_url: null, ...o,
});
const lv = (on_hand: number, o: Partial<StockLevelIn> = {}): StockLevelIn => ({ on_hand, reserved: 0, min_qty: 0, lead_time_days: null, ...o });

describe("availability and reorder", () => {
  it("never goes negative", () => { expect(available(5, 2)).toBe(3); expect(available(1, 4)).toBe(0); });
  it("is low only with a minimum set and availability below it", () => {
    expect(isLow(0, 0, 0)).toBe(false);
    expect(isLow(2, 0, 3)).toBe(true);
    expect(isLow(3, 0, 3)).toBe(false);
    expect(isLow(3, 1, 3)).toBe(true);
  });
  it("reorders up to max, else min, else nothing", () => {
    expect(reorderQty(1, 0, 3, 8)).toBe(7);
    expect(reorderQty(1, 0, 3, null)).toBe(2);
    expect(reorderQty(5, 0, 3, 8)).toBe(0);
    expect(reorderQty(3, 2, 3, 6)).toBe(5);
  });
});

describe("reserve rules", () => {
  it("allows what is available and says why not otherwise", () => {
    expect(reserveCheck(3, 1, 2)).toBeNull();
    expect(reserveCheck(3, 1, 3)).toContain("Only 2 available");
    expect(reserveCheck(3, 0, 0)).toContain("at least 1");
    expect(reserveCheck(3, 0, 1.5)).toContain("at least 1");
  });
});

describe("line coverage", () => {
  it("counts covered, lists gaps riskiest first with cited reasons", () => {
    const parts = [lp("A", { criticality: 2 }), lp("B", { criticality: 5 }),
      lp("C", { criticality: 5, lifecycle_status: "discontinued", lifecycle_source_url: "https://v.example/n" }), lp("D")];
    const stock = new Map<string, StockLevelIn>([[partKey("A", null), lv(2)], [partKey("B", null), lv(0, { lead_time_days: 30 })],
      [partKey("D", null), lv(1, { min_qty: 2 })]]);
    const c = lineCoverage(parts, stock);
    expect([c.covered, c.total]).toEqual([1, 4]);
    expect(c.gaps.map((g) => g.catalog_number)).toEqual(["C", "B", "D"]);
    expect(c.gaps[0].reasons.join(" ")).toContain("https://v.example/n");
    expect(c.gaps[1].reasons.join(" ")).toContain("A machine");
    expect(c.gaps.every((g) => g.reasons.every((r) => r.includes("(source:")))).toBe(true);
    expect(coverageHeadline(c)).toBe("Critical spares covered: 1 of 4");
  });
  it("does not count another series or reserved stock as cover; one part on two machines counts once", () => {
    expect(lineCoverage([lp("X", { key: partKey("X", "B") })], new Map([[partKey("X", "A"), lv(3)]])).covered).toBe(0);
    expect(lineCoverage([lp("A")], new Map([[partKey("A", null), lv(1, { reserved: 1 })]])).covered).toBe(0);
    const c = lineCoverage([lp("A", { machine_name: "M1" }), lp("A", { machine_name: "M2", qty_installed: 2 })], new Map());
    expect(c.total).toBe(1);
    expect(c.gaps[0].machines).toEqual(["M1", "M2"]);
    expect(c.gaps[0].installed).toBe(3);
  });
  it("says so when nothing is listed", () => { expect(coverageHeadline({ covered: 0, total: 0 })).toBe("No critical spares listed yet"); });
});

describe("catalog and CSV helpers", () => {
  it("splits series", () => {
    expect(splitCatalog("1756-l61/b")).toEqual({ base: "1756-L61", series: "B" });
    expect(display("1756-L61", "B")).toBe("1756-L61/B");
    expect(splitCatalog("brg-6204").series).toBeNull();
  });
  it("reads aliased headers and keeps the row number", () => {
    const rows = readTable("Part Number,Qty,Critical\nBRG-1,4,yes\n,1,no\n", ["catalog_number", "qty_installed", "critical"]);
    expect(rows).toEqual([{ row: 2, catalog_number: "BRG-1", qty_installed: "4", critical: "yes" }, { row: 3, catalog_number: null, qty_installed: "1", critical: "no" }]);
    expect(() => readTable("a,b\n1,2\n", ["catalog_number"])).toThrow(/catalog number/i);
  });
  it("neutralises formulas in the purchasing export", () => {
    const out = reorderCsv([{ catalog_number: "=cmd()", vendor: "V, Inc", description: null, bin: "A1", on_hand: 1, reserved: 0, min_qty: 3, max_qty: 8, reorder_qty: 7, unit_cost: null, lead_time_days: null }]);
    expect(out).toContain("'=cmd()");
    expect(out).toContain('"V, Inc"');
  });
  it("splits a reason from its source", () => {
    expect(splitReason("2 available (source: storeroom stock)")).toEqual({ text: "2 available", source: "storeroom stock" });
  });
});
