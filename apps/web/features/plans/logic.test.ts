import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import {
  budgetYearStart, criterionState, daysUntil, linePrice, money, pilotDay, planPrice, recommendPlan, resultsDue, pilotEnd,
  suggestMet, targetLabel, termEnd, validatePicks, validateReferral, validateSign, validUntil, resultsPdfPath,
} from "./logic";
import { CRITERIA, MESSAGING, MOCK_BOOK, mockPlans, seedPlans } from "./mock-plans";
import type { PlanCriterion } from "./types";

const PLANT = { id: "p1", name: "Plant North", lines: [{ id: "l1", name: "Filler line 1" }, { id: "l2", name: "Line 2" }] };

test("offline price book equals rules.pricing.PRICE_BOOK", () => {
  const src = readFileSync(new URL("../../../../packages/rules/src/rules/pricing.py", import.meta.url), "utf8");
  for (const k of ["first_line", "extra_line", "plant_cap", "pilot_days", "pilot_results_day", "quote_valid_days"] as const) {
    const m = new RegExp(`^\\s+${k}: int = (\\d+)`, "m").exec(src);
    assert.equal(Number(m?.[1]), MOCK_BOOK[k], k);
  }
});

test("plan prices mirror the rules: first line, cheaper extra lines, plant cap", () => {
  assert.deepEqual([1, 2, 3, 4].map((n) => linePrice(MOCK_BOOK, n)), [6000, 9000, 12000, 15000]);
  assert.equal(planPrice(MOCK_BOOK, "plant", 6).amount, 12000);
  assert.equal(planPrice(MOCK_BOOK, "plant", 6).cap_applied, true);
  assert.equal(planPrice(MOCK_BOOK, "line", 6).amount, 21000);
  assert.equal(planPrice(MOCK_BOOK, "pilot", 1).amount, 0);
  assert.equal(recommendPlan(MOCK_BOOK, 3), "line");
  assert.equal(recommendPlan(MOCK_BOOK, 4), "plant");
  assert.equal(money(12000), "$12,000");
});

test("dates: next budget year, one-year term, pilot day 25, quote valid 60 days", () => {
  assert.equal(budgetYearStart("2026-12-08", 1), "2027-01-01");
  assert.equal(budgetYearStart("2027-01-01", 1), "2028-01-01");
  assert.equal(budgetYearStart("2026-06-30", 7), "2026-07-01");
  assert.equal(termEnd("2027-01-01"), "2027-12-31");
  assert.equal(termEnd("2028-02-29"), "2029-02-28");
  assert.equal(pilotEnd("2027-01-04"), "2027-02-02");
  assert.equal(resultsDue("2027-01-04"), "2027-01-28");
  assert.equal(validUntil("2026-12-08"), "2027-02-06");
  assert.equal(daysUntil("2027-01-28", "2027-01-20"), 8);
  assert.equal(pilotDay("2027-01-04", "2027-01-28"), 25);
  assert.equal(pilotDay("2027-01-04", "2026-12-31"), 0);
});

test("the person's confirmation wins over the rule check", () => {
  const c = { key: "k", label: "", unit: "parts", direction: "at_least", target: 10, observed: 14, suggested_met: true,
    met: null, confirmed_by: null, confirmed_at: null, evidence: [], evidence_hint: "hint" } as PlanCriterion;
  assert.match(criterionState(c).label, /to confirm/);
  assert.equal(criterionState({ ...c, met: false }).label, "Not met · confirmed");
  assert.equal(criterionState({ ...c, met: true }).tone, "success");
  assert.equal(criterionState({ ...c, observed: null, suggested_met: null }).hint, "hint");
  assert.equal(suggestMet("at_most", 8, 9), false);
  assert.equal(suggestMet("at_least", 10, null), null);
  assert.equal(targetLabel({ target: 20, unit: "percent", direction: "at_least" }), "at least 20%");
});

test("form checks", () => {
  assert.match(validatePicks([{ key: "discontinued_no_spare" }], CRITERIA)!, /2 or 3/);
  assert.equal(validatePicks([{ key: "discontinued_no_spare" }, { key: "mttr_repeat_faults" }], CRITERIA), null);
  assert.match(validatePicks([{ key: "discontinued_no_spare" }, { key: "mttr_repeat_faults", target: 200 }], CRITERIA)!, /at most 100/);
  assert.match(validateSign("", "2026-12-20", "2026-12-08")!, /name/);
  assert.match(validateSign("Pat", "2026-12-01", "2026-12-08")!, /before/);
  assert.equal(validateSign("Pat", "2026-12-20", "2026-12-08"), null);
  assert.match(validateReferral("Northwind", "bad code")!, /3 to 40/);
  assert.equal(validateReferral("Northwind", ""), null);
  assert.equal(resultsPdfPath("a b", true), "/plans/a%20b/results.pdf?cobrand=true");
});

test("offline flow: seeded pilot, evidence, confirm, quote for next budget year, sign", () => {
  const db = seedPlans("2027-01-28");
  const page = mockPlans.plantPlan(db, PLANT);
  assert.equal(page.messaging[0], "First line free for 30 days.");
  assert.equal(MESSAGING[2].includes("CMMS"), true);
  assert.equal(page.current?.kind, "pilot");
  const planId = page.current!.id;
  let d = mockPlans.plan(db, PLANT, planId);
  assert.equal(d.summary.headline, "1 of 3 success criteria met and confirmed; 2 still to confirm.");
  assert.throws(() => mockPlans.startPilot(db, PLANT, { line_id: "l2", fiscal_year_start_month: 1,
    criteria: [{ key: "discontinued_no_spare" }, { key: "mttr_repeat_faults" }] }), /already has a pilot/);
  mockPlans.confirm(db, PLANT, planId, "mttr_repeat_faults", true);
  mockPlans.evidence(db, PLANT, planId, "cited_rungs_check_out", { text: "12 of 12 rungs checked", value: 100 });
  mockPlans.confirm(db, PLANT, planId, "cited_rungs_check_out", true);
  d = mockPlans.plan(db, PLANT, planId);
  assert.equal(d.summary.headline, "All 3 success criteria met and confirmed.");
  const q = mockPlans.quote(db, PLANT, planId, {});
  const plantQ = mockPlans.quote(db, { ...PLANT, lines: [...PLANT.lines, { id: "l3", name: "L3" }, { id: "l4", name: "L4" }, { id: "l5", name: "L5" }] }, planId, { kind: "plant" });
  assert.ok(plantQ.notes.some((n) => n.includes("Per line, these 5 lines would be $18,000 a year.")));
  assert.deepEqual([q.kind, q.lines, q.amount, q.start_date, q.end_date, q.valid_until], ["line", 2, 9000, "2028-01-01", "2028-12-31", "2027-03-29"]);
  assert.throws(() => mockPlans.quote(db, PLANT, planId, { lines: 5 }), /at most/);
  assert.equal(mockPlans.sign(db, q.id, { signed_by_name: "Pat", signed_on: "2027-02-01" }).status, "signed");
  assert.throws(() => mockPlans.sign(db, q.id, { signed_by_name: "Pat", signed_on: "2027-02-01" }), /cannot be signed/);
  mockPlans.referral(db, PLANT.id, { integrator: "Northwind  Controls", code: "NWC-2027" });
  const after = mockPlans.plantPlan(db, PLANT);
  assert.equal(after.referral?.integrator, "Northwind Controls");
  assert.equal(after.referral_link, "https://racklore.ai/?ref=NWC-2027#waitlist");
  assert.equal(JSON.stringify(after).match(/card|cvv|iban/i), null);
});
