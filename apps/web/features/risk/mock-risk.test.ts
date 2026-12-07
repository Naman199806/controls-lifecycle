import { test } from "node:test";
import assert from "node:assert/strict";
import { bandFor, mockRisk, sortByRisk } from "./mock-risk";
import type { RiskItemIn } from "../../lib/types";

const dev = (name: string, catalog: string) => ({
  name, catalog_number: catalog, raw_catalog_number: catalog, inhibited: false, is_controller: false,
});

test("bands follow the score thresholds", () => {
  assert.equal(bandFor(0), "low");
  assert.equal(bandFor(24), "low");
  assert.equal(bandFor(25), "medium");
  assert.equal(bandFor(50), "high");
  assert.equal(bandFor(75), "critical");
  assert.equal(bandFor(100), "critical");
});

test("scores are deterministic, explained by factors, and roll up per machine", () => {
  const items: RiskItemIn[] = [
    { device: dev("PLC1", "1756-L71"), criticality: 5, lifecycle_status: "discontinued", firmware_age_years: 9, downtime_cost_per_hour: 4800, match: { match_type: "no_spare", qty_available: 0 } },
    { device: dev("IO1", "1756-IB16"), criticality: 1, lifecycle_status: "active", match: { match_type: "exact", qty_available: 2 } },
  ];
  const a = mockRisk({ items });
  const b = mockRisk({ items });
  assert.deepEqual(a, b);
  assert.equal(a.scores.length, 2);
  const [hi, lo] = a.scores;
  assert.ok(hi.score > lo.score);
  assert.equal(hi.score, hi.factors.reduce((s, f) => s + f.points, 0) > 100 ? 100 : hi.factors.reduce((s, f) => s + f.points, 0));
  for (const f of hi.factors) assert.ok(f.reason.length > 0);
  assert.equal(a.machine.max_score, hi.score);
  assert.equal(a.machine.band, hi.band);
  assert.equal(a.machine.device_count, 2);
  assert.equal(Object.values(a.machine.counts).reduce((s, n) => s + (n ?? 0), 0), 2);
  assert.ok(a.machine.top_drivers.length <= 5);
  const pts = a.machine.top_drivers.map((d) => d.points);
  assert.deepEqual(pts, [...pts].sort((x, y) => y - x));
  assert.equal(a.machine.top_drivers[0].device_name, "PLC1");
});

test("an empty machine is low risk with no drivers", () => {
  const r = mockRisk({ items: [] });
  assert.equal(r.machine.max_score, 0);
  assert.equal(r.machine.band, "low");
  assert.deepEqual(r.machine.top_drivers, []);
});

test("sortByRisk orders rows by score, either way, unknown scores last", () => {
  const rows = [{ n: "a", s: 10 }, { n: "b", s: undefined }, { n: "c", s: 80 }];
  assert.deepEqual(sortByRisk(rows, (r) => r.s, "desc").map((r) => r.n), ["c", "a", "b"]);
  assert.deepEqual(sortByRisk(rows, (r) => r.s, "asc").map((r) => r.n), ["a", "c", "b"]);
});
