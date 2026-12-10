import { test } from "node:test";
import assert from "node:assert/strict";
import {
  INBOX_HREF, NO_COUNTS, countsWithout, foundLabel, groupByLine, reasonProblem, recordsLabel, refKind, safeHref,
} from "./logic";
import { mockSuggestions, seedSuggestions } from "./mock";

test("cards group by line, newest line first, newest card first inside a line", () => {
  const groups = groupByLine(seedSuggestions());
  assert.deepEqual(groups.map((g) => [g.lineName, g.items.length]), [["Bottling line 3", 3], ["Canning line 1", 1]]);
  assert.deepEqual(groups[0].items.map((x) => x.kind), ["repeat_stop", "week_change", "pm_change"]);
  const unnamed = groupByLine([{ ...seedSuggestions()[0], line_name: null }]);
  assert.equal(unnamed[0].lineName, "Unnamed line");
});

test("only pages of this app are opened", () => {
  assert.equal(safeHref("/incidents/new?code=E-101"), "/incidents/new?code=E-101");
  for (const bad of ["//evil.example", "https://evil.example", "javascript:alert(1)", "/\\evil", "", null]) {
    assert.equal(safeHref(bad), INBOX_HREF);
  }
});

test("a reject needs a short reason", () => {
  assert.equal(reasonProblem("  "), "Say why, in a few words.");
  assert.equal(reasonProblem("no"), "Say why, in a few words.");
  assert.equal(reasonProblem("Already on order"), null);
  assert.match(reasonProblem("x".repeat(501)) ?? "", /under 500/);
});

test("labels", () => {
  assert.equal(recordsLabel(0), "No records cited");
  assert.equal(recordsLabel(1), "1 record");
  assert.equal(recordsLabel(4), "4 records");
  const now = Date.parse("2027-01-11T12:00:00Z");
  assert.equal(foundLabel("2027-01-11T05:30:00Z", now), "Found today");
  assert.equal(foundLabel("2027-01-10T05:30:00Z", now), "Found yesterday");
  assert.equal(foundLabel("2027-01-04T05:30:00Z", now), "Found 7 days ago");
  assert.equal(foundLabel("bad", now), "");
  assert.equal(foundLabel("2027-01-04T05:30:00Z", 0), "");
  assert.equal(refKind("downtime_event:8812"), "Stop log");
  assert.equal(refKind("plc_change:3f2a"), "PLC change");
  assert.equal(refKind("whatever:1"), "Record");
});

test("counts drop by one on a decision and never go below zero", () => {
  const c = countsWithout({ ...NO_COUNTS, all: 2, spare_at_risk: 1, pm_change: 1 }, "spare_at_risk");
  assert.deepEqual(c, { ...NO_COUNTS, all: 1, pm_change: 1 });
  assert.deepEqual(countsWithout(NO_COUNTS, "pm_change"), NO_COUNTS);
});

test("mock inbox: accept returns the page, a decided card cannot be decided again", () => {
  const db = { items: seedSuggestions() };
  assert.equal(mockSuggestions.page(db).counts.all, 4);
  const first = db.items[0];
  const out = mockSuggestions.accept(db, first.id);
  assert.equal(out.href, first.action.href);
  assert.equal(mockSuggestions.page(db).counts.all, 3);
  assert.throws(() => mockSuggestions.reject(db, first.id, "too late"), /accepted/);
  const r = mockSuggestions.reject(db, db.items[3].id, "Two are on order");
  assert.equal(r.reject_reason, "Two are on order");
});
