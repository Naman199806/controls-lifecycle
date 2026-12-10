import { test } from "node:test";
import assert from "node:assert/strict";
import { agoLabel, candidateKey, draftedLine, fixLabel, forMachine, headline, typicalLabel, wayLabel } from "./logic";
import { DEMO_CANDIDATES } from "./demo-data";
import type { Candidate, DraftOut } from "./types";

const c = (over: Partial<Candidate>): Candidate => ({ ...DEMO_CANDIDATES.items[0], ...over });

test("the way reads as the part, or as the confirmed summary", () => {
  assert.equal(wayLabel({ way: "part", way_value: "VC-40" }), "with part VC-40");
  assert.equal(wayLabel({ way: "summary", way_value: "Replaced the cups" }), "the same way (confirmed summary)");
  assert.equal(headline(c({ count: 4, way: "part", way_value: "VC-40" })), "Fixed 4 times with part VC-40 in 6 months");
});

test("typical time in minutes or hours, none when no fix recorded it", () => {
  assert.equal(typicalLabel(40), "typically 40 min");
  assert.equal(typicalLabel(60), "typically 1 h");
  assert.equal(typicalLabel(95), "typically 1 h 35 min");
  assert.equal(typicalLabel(null), null);
});

test("ago label", () => {
  const now = new Date("2026-12-10T08:00:00Z");
  assert.equal(agoLabel("2026-12-10T07:00:00Z", now), "today");
  assert.equal(agoLabel("2026-12-09T07:00:00Z", now), "yesterday");
  assert.equal(agoLabel("2026-11-30T08:00:00Z", now), "10 days ago");
  assert.equal(agoLabel("2026-06-01T08:00:00Z", now), "2026-06-01");
  assert.equal(agoLabel("nope", now), "");
});

test("a fix names its record and time", () => {
  assert.equal(fixLabel({ id: "wo:1", source: "work_order", title: "x", fixed_at: "2026-09-02T10:00:00Z", minutes: 50,
    parts: [], href: null }), "Work order · 2026-09-02 · 50 min");
  assert.equal(fixLabel({ id: "inc:1", source: "incident", title: "x", fixed_at: "2026-09-02T10:00:00Z", minutes: null,
    parts: [], href: null }), "Incident · 2026-09-02");
});

test("one machine's entry shows only its candidates, most fixes first", () => {
  const items = [c({ machine_id: "a", fault_code: "E1", count: 3, last_at: "2026-12-01" }),
    c({ machine_id: "b", fault_code: "E2", count: 5 }),
    c({ machine_id: "a", fault_code: "E3", count: 4 })];
  assert.deepEqual(forMachine(items, "a").map((x) => x.fault_code), ["E3", "E1"]);
  assert.deepEqual(forMachine(items).map((x) => x.fault_code), ["E2", "E3", "E1"]);
  assert.equal(candidateKey({ machine_id: "a", fault_code: "e-101" }), "a:E101");
});

test("the drafted line says it is a draft an engineer approves", () => {
  const d: DraftOut = { sop_id: "s", line_id: "l", machine_id: "m", fault_code: "E-101", title: "t", status: "draft",
    href: "/x", ai_status: "ok", message: null, label: "", steps: 4, cited_fixes: 3, dropped: 1, has_loto: true, manual_pages: 1 };
  assert.equal(draftedLine(d), "Draft ready: 4 steps from 3 fixes, LOTO procedure first, 1 uncited or unsafe line left out. "
    + "An engineer edits and approves it before it is live.");
  assert.match(draftedLine({ ...d, steps: 1, dropped: 0, has_loto: false }), /^Draft ready: 1 step from 3 fixes\. /);
});

test("demo data follows the rule's shape: 3+ fixes, each cited", () => {
  for (const x of DEMO_CANDIDATES.items) {
    assert.ok(x.count >= DEMO_CANDIDATES.min_fixes && x.fixes.length === x.count);
    assert.ok(x.fixes.every((f) => /^(inc|wo):/.test(f.id)));
  }
});
