import { test } from "node:test";
import assert from "node:assert/strict";
import {
  K_MIN_PLANTS, NEVER_SHARED, SHARE_OPTIONS, codeKey, fmtDays, groupStats, isHttps, parseFaultCodes, reachText,
  shareSummary, statValue,
} from "./logic";
import { MOCK_STATS } from "./mock";
import type { FieldStat } from "./types";

test("the threshold is three plants", () => {
  assert.equal(K_MIN_PLANTS, 3);
  assert.equal(MOCK_STATS.k, 3);
  for (const s of MOCK_STATS.items) assert.ok(s.plant_count >= 3, `${s.kind} ${s.key}`);
});

test("reach never shows a number below k", () => {
  assert.match(reachText({ k: 3, plants: null, fewer_than_k: true })!, /Fewer than 3/);
  assert.match(reachText({ k: 3, plants: 7, fewer_than_k: false })!, /^7 plants/);
  assert.equal(reachText(null), null);
});

test("share summary names what is shared", () => {
  assert.equal(shareSummary(null), "Not shared");
  assert.equal(shareSummary({ fault_counts: false, part_failures: false, mtbf: false, fixes: false }), "Not shared");
  assert.equal(shareSummary({ fault_counts: true, part_failures: false, mtbf: true, fixes: false }),
    "Sharing failure counts by fault code, MTBF");
  assert.equal(SHARE_OPTIONS.length, 4);
  assert.ok(NEVER_SHARED.some((n) => /people/i.test(n)) && NEVER_SHARED.some((n) => /free text/i.test(n)));
});

test("fault codes paste: separators, duplicates and empty rows", () => {
  const { codes, bad } = parseFaultCodes([
    "# code | meaning | causes | remedy",
    "E-101 | Infeed jam | Bottle down; Sensor B12 dirty | Clear the infeed",
    "E-7\tGuard open",
    "e 101 | duplicate of E-101",
    "E-9",
    "",
    "AL.016 | | | Reset the drive",
  ].join("\n"));
  assert.deepEqual(codes.map((c) => c.code), ["E-101", "E-7", "AL.016"]);
  assert.deepEqual(codes[0].causes, ["Bottle down", "Sensor B12 dirty"]);
  assert.equal(codes[2].remedy, "Reset the drive");
  assert.deepEqual(bad, [4, 5]);
});

test("code keys match the API's", () => {
  assert.equal(codeKey("E-101"), "E101");
  assert.equal(codeKey("e 101"), "E101");
  assert.equal(codeKey("AL.016"), "AL16");
  assert.equal(codeKey("Err 0021"), "ERR21");
});

test("stat values and grouping", () => {
  const base = { product_id: "p", model: "FX-200", key: "", plant_count: 3, window_days: 365, computed_at: "" };
  assert.equal(statValue({ ...base, kind: "fault_code", event_count: 1 } as FieldStat), "1 time");
  assert.equal(statValue({ ...base, kind: "part_interval", event_count: 4, value: 120 } as FieldStat), "4 months typical");
  assert.equal(fmtDays(400), "1.1 years");
  assert.equal(fmtDays(12.4), "12 days");
  const g = groupStats(MOCK_STATS.items);
  assert.deepEqual(g.map((m) => m.model), ["FX-200", "FX-300"]);
  assert.deepEqual(g[0].kinds.map((k) => k.kind), ["fault_code", "part_interval", "mtbf", "common_fix"]);
});

test("manual links must be https", () => {
  assert.ok(isHttps("https://oem.example/manuals/fx200.pdf"));
  assert.ok(!isHttps("http://oem.example/m.pdf"));
  assert.ok(!isHttps("javascript:alert(1)"));
});
