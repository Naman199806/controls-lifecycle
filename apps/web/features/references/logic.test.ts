import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import {
  canMove, dateLabel, metricLine, numbersIn, PROGRAM, sourceLabel, statusBadge, storyChecks, unbackedNumbers, validateApprove,
  validateCall,
} from "./logic";
import { mockReferences, seedReferences } from "./mock-references";
import type { Story, StoryMetric } from "./types";

const METRICS: StoryMetric[] = [
  { key: "result:r1", label: "Found 14 discontinued parts with no spare", value: 14, unit: "parts", source: "pilot_result:r1", evidence: ["device:abc"] },
  { key: "criterion:stop_hours_avoided", label: "Avoids at least 4 hours of unplanned stop", value: 6, unit: "hours", target: 4, met: true, source: "pilot_criteria:stop_hours_avoided", evidence: [] },
  { key: "plan:days", label: "Pilot length", value: 30, unit: "days", source: "plan:p1", evidence: [] },
];

test("program terms are word for word the API's and the design-partners doc", () => {
  const py = readFileSync(new URL("../../../../services/api/src/api/routes/references.py", import.meta.url), "utf8");
  const doc = readFileSync(new URL("../../../../docs/commercial/design-partners.md", import.meta.url), "utf8");
  for (const line of [...PROGRAM.we_ask, ...PROGRAM.promises, ...PROGRAM.you_get.slice(1)]) {
    assert.ok(py.includes(`"${line}"`), line);
    assert.ok(doc.includes(line), line);
  }
  assert.equal(PROGRAM.you_get[0], "A free 30-day pilot on one line.");
  assert.ok(doc.includes(PROGRAM.you_get[0]));
});

test("numbers in the words must be carried by a confirmed fact (same rule as the store)", () => {
  assert.deepEqual(numbersIn("Found 14,000.0 parts in 30 days."), ["14,000.0", "30"]);
  assert.deepEqual(unbackedNumbers("Found 14 parts and avoided 6 hours in a 30 day pilot (target 4).", METRICS), []);
  assert.deepEqual(unbackedNumbers("Saved 40 hours and 25% of downtime.", METRICS), ["40", "25"]);
  assert.deepEqual(unbackedNumbers("Found 14,000 parts.", [{ ...METRICS[0], value: 14000, label: "Parts" }]), []);
});

test("story checks: words, numbers, named or anonymised, quote needs who said it", () => {
  const s = (over: Partial<Story>): Story => ({
    id: "s1", plan_id: "p1", status: "plant_review", anonymised: true, anonymised_label: null, display_name: null, who: null,
    title: "14 parts", problem: "", found: "Racklore found 14 parts.", quote: null, quote_by: null, metrics: METRICS,
    ai_model: null, approved_by_name: null, approved_at: null, withdrawn_at: null, created_at: "", updated_at: "",
    public: false, label: "", ...over,
  });
  assert.deepEqual(storyChecks(s({}), "submit"), []);
  assert.match(storyChecks(s({}), "approve")[0], /anonymised label/);
  assert.deepEqual(storyChecks(s({ anonymised_label: "Tier 1 automotive supplier, Ohio" }), "approve"), []);
  assert.match(storyChecks(s({ anonymised: false }), "approve")[0], /company name/);
  assert.match(storyChecks(s({ found: "" }), "submit")[0], /what Racklore found/);
  assert.match(storyChecks(s({ found: "Saved 40 hours." }), "submit")[0], /40/);
  assert.match(storyChecks(s({ quote: "Great.", quote_by: null }), "submit")[0], /who said it/);
  assert.match(storyChecks(s({ quote: "Saved 99 hours.", quote_by: "Plant manager" }), "submit")[0], /99/);
});

test("status moves and badges", () => {
  assert.ok(canMove("draft", "plant_review") && canMove("plant_review", "approved") && canMove("approved", "withdrawn"));
  assert.ok(!canMove("draft", "approved") && !canMove("withdrawn", "draft") && !canMove("approved", "draft"));
  assert.deepEqual(statusBadge("approved"), { tone: "success", label: "Published" });
  assert.equal(statusBadge("plant_review").label, "With the plant for review");
});

test("approve and call validation", () => {
  assert.equal(validateApprove("  "), "Enter the name of the person approving the story.");
  assert.equal(validateApprove("Dana"), null);
  const call = { contact_name: "Pat", contact_role: "Maintenance manager", contact_email: "", consent: true as const,
    consent_by_name: "Pat", availability: "Tuesdays", max_calls_per_quarter: 2, story_id: null };
  assert.equal(validateCall(call), null);
  assert.match(validateCall({ ...call, consent_by_name: "" }) ?? "", /consent/);
  assert.match(validateCall({ ...call, contact_email: "nope" }) ?? "", /email/);
  assert.match(validateCall({ ...call, max_calls_per_quarter: 20 }) ?? "", /1 to 12/);
});

test("metric lines and sources", () => {
  assert.equal(metricLine(METRICS[1]), "6 hours (target 4, met)");
  assert.equal(metricLine({ ...METRICS[0], value: 14000 }), "14,000 parts");
  assert.equal(sourceLabel("pilot_result:r1"), "Confirmed pilot result");
  assert.equal(sourceLabel("pilot_criteria:x"), "Confirmed success criterion");
  assert.equal(sourceLabel("plan:p1"), "Pilot plan dates");
});

test("offline mock: draft only from confirmed results, review, approve, public, withdraw", () => {
  const db = seedReferences();
  const page = mockReferences.page(db);
  assert.equal(page.ended_pilots.length, 1);
  assert.equal(page.stories.length, 0);                                            // no sample story is pre-approved
  const d = mockReferences.draft(db, page.ended_pilots[0].plan_id);
  assert.equal(d.ai_status, "skipped");
  assert.ok(d.story.metrics.every((m) => /^(pilot_result|pilot_criteria|plan):/.test(m.source)));
  assert.ok(!d.story.metrics.some((m) => m.label.includes("Not confirmed")));
  const id = d.story.id;
  assert.throws(() => mockReferences.approve(db, id, "Dana"), /plant_review/);
  mockReferences.patch(db, id, { found: "Racklore found 3 parts and saved 40 hours." });
  assert.throws(() => mockReferences.submit(db, id), /40/);
  mockReferences.patch(db, id, { found: d.story.found });
  mockReferences.submit(db, id);
  assert.throws(() => mockReferences.approve(db, id, "Dana"), /anonymised label/);
  mockReferences.patch(db, id, { anonymised_label: "Sample: packaging plant" });
  const ok = mockReferences.approve(db, id, "Dana");
  assert.equal(ok.public, true);
  assert.equal(mockReferences.withdraw(db, id).status, "withdrawn");
});

test("calendar dates are not shifted by the time zone", () => {
  assert.equal(dateLabel("2027-01-04"), "Jan 4, 2027");
  assert.equal(dateLabel(null), "");
});
