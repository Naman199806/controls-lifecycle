import { test } from "node:test";
import assert from "node:assert/strict";
import { codeKey, countsLine, groupByTier, orderedBulletins } from "./fixes-logic";
import { MOCK_BULLETIN, mockFixes } from "./fixes-mock";

test("the demo fault ranks OEM first, then plant fixes, then manual pages, each with a reason", () => {
  const f = mockFixes("mach-press", "e415");
  const tiers = f.items.map((i) => i.tier);
  assert.deepEqual(tiers, ["oem", "oem", "plant", "plant", "manual"]);
  assert.deepEqual(f.items.map((i) => i.position), [1, 2, 3, 4, 5]);
  assert.ok(f.items.every((i) => i.reason.length > 10));
  assert.deepEqual(f.counts, { oem: 2, plant: 2, manual: 1 });
  assert.equal(f.sops[0].same_code, true);
  assert.equal(f.bulletins[0].alert_text, "Bulletin: firmware 2.1 fixes fault E415");
});

test("groupByTier keeps the API's order and drops empty tiers", () => {
  const g = groupByTier(mockFixes("mach-press", "E-415").items);
  assert.deepEqual(g.map((x) => [x.tier, x.items.length]), [["oem", 2], ["plant", 2], ["manual", 1]]);
  assert.deepEqual(groupByTier([]), []);
});

test("counts line, and the empty sentence", () => {
  assert.equal(countsLine(mockFixes("mach-press", "E-415")), "2 OEM entries · 2 plant fixes · 1 manual page");
  assert.match(countsLine(mockFixes("other", "E-1")), /^Nothing on file/);
});

test("bulletins: open only, urgent first", () => {
  const urgent = { ...MOCK_BULLETIN, id: "u", bulletin: { ...MOCK_BULLETIN.bulletin, severity: "urgent" as const } };
  const done = { ...MOCK_BULLETIN, id: "d", status: "acknowledged" as const };
  assert.deepEqual(orderedBulletins([MOCK_BULLETIN, done, urgent]).map((b) => b.id), ["u", MOCK_BULLETIN.id]);
});

test("code keys match the API", () => {
  assert.equal(codeKey(" e-0415 "), "E415");
  assert.equal(codeKey("AL.016"), "AL16");
  assert.equal(codeKey(null), "");
});

test("no verdict words in the mock", () => {
  const text = JSON.stringify(mockFixes("mach-press", "E-415")).toLowerCase();
  assert.ok(!text.includes("compatible") && !text.includes("safe to install"));
});
