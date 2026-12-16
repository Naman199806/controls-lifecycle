import { test } from "node:test";
import assert from "node:assert/strict";
import {
  approvalOf, breachCount, causeTotals, cleanForm, EXISTING_KIND_DEPARTMENT, KINDS, kindsFor, needsEscalation, slaDue, titleFor,
} from "./logic";

const T0 = Date.parse("2026-03-02T08:00:00Z");
const H = 3_600_000;

test("every new department has its own kinds, each with a team, an SLA and a short form", () => {
  assert.deepEqual(kindsFor("process_engineering").map((k) => k.key), ["eng_change", "standard_work", "cycle_time_study"]);
  assert.deepEqual(kindsFor("continuous_improvement").map((k) => k.key), ["ci_idea", "kaizen", "a3"]);
  assert.deepEqual(kindsFor("npi").map((k) => k.key), ["npi_issue", "ppap_item", "gate_review"]);
  assert.deepEqual(kindsFor("plant_leadership").map((k) => k.key), ["escalation"]);
  for (const k of KINDS) assert.ok(k.team && k.slaHours > 0 && k.fields.length <= 3, k.key);
  for (const d of ["production", "maintenance", "quality", "controls"] as const) {
    assert.equal(kindsFor(d).length, 0);
    assert.ok(Object.values(EXISTING_KIND_DEPARTMENT).includes(d), d);
  }
});

test("forms are checked and titled", () => {
  assert.equal(cleanForm("eng_change", { what: "x", why: "y" }).ok, false);
  assert.equal(cleanForm("ci_idea", { category: "fun" }).ok, false);
  assert.equal(titleFor("npi_issue", { product: "750 ml", issue: "Label skew" }), "Launch issue: Label skew");
  assert.equal(titleFor("ci_idea", { category: "safety" }), "Improvement idea: Safety idea");
});

test("SLA timers and two breaches before escalation", () => {
  const due = slaDue("npi_issue", T0, {});
  assert.equal(due, T0 + 48 * H);
  assert.equal(breachCount(T0, due, due), 0);
  assert.equal(breachCount(T0, due, due + H), 1);
  assert.equal(needsEscalation(T0, due, T0 + 96 * H), false);
  assert.equal(needsEscalation(T0, due, T0 + 97 * H), true);
});

test("an engineering change needs both teams; a reject or a change request wins", () => {
  const d = (team: string, decision: "approve" | "reject" | "changes") => ({ team, decision, by_name: "A", comment: "" });
  assert.equal(approvalOf([d("Quality", "approve")]).state, "pending");
  assert.equal(approvalOf([d("Quality", "approve"), d("Production", "approve")]).state, "approved");
  assert.equal(approvalOf([d("Quality", "approve"), d("Production", "reject")]).state, "rejected");
  assert.equal(approvalOf([d("Quality", "changes"), d("Quality", "approve"), d("Production", "approve")]).state, "approved");
});

test("cause minutes are the tagged parts' minutes", () => {
  assert.deepEqual(causeTotals([
    { minutes: 12, department_key: "quality" }, { minutes: 3, department_key: "quality" },
    { minutes: 9, department_key: null }, { minutes: 7, department_key: "controls" },
  ]), { quality: 15, controls: 7, process_engineering: 0 });
});
