import { test } from "node:test";
import assert from "node:assert/strict";
import {
  KINDS, KIND_LABEL, STATUSES, STATUS_LABEL, STATUS_TONE, approvalLine, canMarkImplemented, canVerify, emptyForm,
  registerPath, rpnLabel, slotWho, unapprovedSummary, validateForm,
} from "./logic";
import type { MocRouting } from "./types";

const slot = (over: Partial<MocRouting["slots"][number]> = {}) => ({
  key: "line_owner" as const, label: "Line owner", rule: "MOC-ROUTE-1", source: "ISO 9001:2015 8.5.6", candidates: ["u1"],
  candidate_names: ["Olga"], covering: null, satisfied_by: null, satisfied_by_name: null, ...over,
});
const routing = (over: Partial<MocRouting> = {}): MocRouting => ({
  state: "routed", approval: "pending", safety: false, safety_matched: [], slots: [slot()], pending: ["line_owner"],
  rules: ["MOC-ROUTE-1"], reasons: [], warnings: [], can_decide: false, source: "x", ...over,
});

test("every kind and status has a label and tone", () => {
  for (const k of KINDS) assert.ok(KIND_LABEL[k]);
  for (const s of STATUSES) assert.ok(STATUS_LABEL[s] && STATUS_TONE[s]);
});

test("form validation: title, reason, machine, name; rollback plan only to submit", () => {
  const f = emptyForm();
  assert.deepEqual(validateForm(f), ["Give the change a title.", "Say why the change is needed.",
    "Pick at least one affected machine.", "Your name is required."]);
  const ok = { ...f, title: "Jam timer", reason: "Fewer jams", machine_ids: ["m1"], your_name: "Erin" };
  assert.deepEqual(validateForm(ok), []);
  assert.deepEqual(validateForm({ ...ok, submit: true }), ["A rollback plan is required before approval."]);
  assert.deepEqual(validateForm({ ...ok, submit: true, rollback_plan: "Reload the old L5X" }), []);
  assert.equal(validateForm({ ...ok, title: "x".repeat(301) })[0], "The title is at most 300 characters.");
});

test("approval line names what is still owed", () => {
  assert.equal(approvalLine(null), "");
  assert.equal(approvalLine(routing()), "Still needs: Line owner (or cover).");
  assert.equal(approvalLine(routing({ pending: ["line_owner", "controls_engineer"] })),
    "Still needs: Line owner (or cover), Controls engineer.");
  assert.equal(approvalLine(routing({ approval: "approved", pending: [] })), "Every required approver has approved.");
  assert.equal(approvalLine(routing({ state: "unrouted", approval: "blocked" })), "Waiting: nobody available can approve it yet.");
  assert.equal(approvalLine(routing({ approval: "rejected" })), "An approver rejected it.");
});

test("slot text: who approved, who can, who covers, nobody", () => {
  assert.equal(slotWho(slot()), "Olga");
  assert.equal(slotWho(slot({ candidate_names: ["Ben"], covering: "u2" })), "Ben (covering)");
  assert.equal(slotWho(slot({ satisfied_by_name: "Olga" })), "Approved by Olga");
  assert.equal(slotWho(slot({ candidates: [], candidate_names: [] })), "Nobody available");
});

test("only the requester verifies or marks implemented, and only at the right status", () => {
  assert.ok(canVerify({ status: "implemented", mine: true }));
  assert.ok(!canVerify({ status: "implemented", mine: false }) && !canVerify({ status: "approved", mine: true }));
  assert.ok(canMarkImplemented({ status: "approved", mine: true }) && !canMarkImplemented({ status: "review", mine: true }));
});

test("small labels", () => {
  assert.equal(unapprovedSummary({ count: 0 }), "Every detected PLC change has an approved request.");
  assert.equal(unapprovedSummary({ count: 1 }), "1 PLC change without an approved request.");
  assert.equal(unapprovedSummary({ count: 3 }), "3 PLC changes without an approved request.");
  assert.equal(rpnLabel(160, "H"), "RPN 160 · AP H");
  assert.equal(rpnLabel(null, null), "not scored");
  assert.equal(registerPath("l 1", "csv"), "/lines/l%201/moc/register?format=csv");
  assert.equal(registerPath("l1", "pdf", "verified"), "/lines/l1/moc/register?format=pdf&status=verified");
});
