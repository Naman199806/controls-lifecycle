import { test } from "node:test";
import assert from "node:assert/strict";
import {
  RAG_LABEL, RAG_TONE, STATE_LABEL, countByStatus, criterionValue, dayLabel, fmt, refHref, refLabel, sortPilots,
  toPlainText, weekLabel,
} from "./logic";
import { MOCK_PAGES, MOCK_PILOTS, MOCK_TEXTS } from "./mock-data";

test("the plain text matches rules.pilot_week.plain_text for every sample pilot", () => {
  for (const [id, page] of Object.entries(MOCK_PAGES)) assert.equal(toPlainText(page), MOCK_TEXTS[id], id);
});

test("red pilots first, then amber, then green", () => {
  assert.deepEqual(sortPilots(MOCK_PILOTS).map((p) => p.status), ["red", "amber", "green"]);
  assert.deepEqual(countByStatus(MOCK_PILOTS), { red: 1, amber: 1, green: 1 });
});

test("status is never colour alone", () => {
  assert.equal(RAG_LABEL.red, "Needs attention");
  assert.equal(RAG_TONE.red, "danger");
  assert.equal(STATE_LABEL.off_track, "Off track");
});

test("numbers and dates read like the API's", () => {
  assert.equal(fmt(15), "15");
  assert.equal(fmt(8.5), "8.5");
  assert.equal(fmt(null), "none");
  assert.equal(dayLabel("2027-01-04"), "04 Jan");
  assert.equal(dayLabel("2027-01-17", true), "17 Jan 2027");
  assert.equal(weekLabel({ week: 2, weeks_total: 5 }), "Week 2 of 5");
});

test("criterion value carries its unit", () => {
  const c = Object.values(MOCK_PAGES)[0].criteria[0];
  assert.equal(criterionValue({ ...c, value: 15, unit: "percent" }), "15%");
  assert.equal(criterionValue({ ...c, value: 6, unit: "hours" }), "6 hours");
  assert.equal(criterionValue({ ...c, value: null }), "No value yet");
});

test("every flag points at a record, linked where the app has a page", () => {
  const p = { line_id: "L1" };
  assert.equal(refHref("incident:abc", p), "/incidents/abc");
  assert.equal(refHref("line:L1", p), "/lines/L1");
  assert.equal(refHref("criterion:mttr_repeat_faults", p), "/settings/plan");
  assert.equal(refHref("answer:a1", p), "/lines/L1/accuracy");
  assert.equal(refHref("nonsense", p), null);
  assert.equal(refLabel("incident:0190a1b2-0000-7000-8000-000000000001"), "Stop 0190a1b2");
  assert.equal(refLabel("criterion:stop_hours_avoided"), "Criterion stop_hours_avoided");
  for (const page of Object.values(MOCK_PAGES)) for (const f of page.flags) assert.ok(f.ref.includes(":"), f.ref);
});
