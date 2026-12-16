import { test } from "node:test";
import assert from "node:assert/strict";
import { contributionHref, parseTab, recordKind, tabHref, TABS } from "./logic";

test("seven tabs, in the brief's order, each with its own address", () => {
  assert.deepEqual(TABS.map((t) => t.label), ["Overview", "My work", "Scorecard", "Contribution", "Goals", "Alerts", "Setup"]);
  assert.equal(tabHref("overview"), "/me");
  assert.equal(tabHref("work"), "/me?tab=work");
  for (const t of TABS) assert.equal(parseTab(t.key), t.key);
  assert.equal(parseTab("nonsense"), "overview");
  assert.equal(parseTab(null), "overview");
});

test("contribution: the record or the one-pager, staying in the hub", () => {
  assert.equal(recordKind(null), "record");
  assert.equal(recordKind("one-pager"), "one-pager");
  assert.equal(contributionHref("one-pager", "2026-Q4"), "/me?tab=contribution&view=one-pager&period=2026-Q4");
});

