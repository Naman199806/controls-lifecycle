import { test } from "node:test";
import assert from "node:assert/strict";
import { canMove, metricValue, numbersIn, sendChecks, statusBadge, unbackedNumbers, validateApproval, windowLabel } from "./logic";
import { mockCaseStudies, seedCaseStudies } from "./mock-case-studies";
import type { CaseStudy, CaseStudyMetric } from "./types";

const W = { start: "2027-01-04", end: "2027-02-02" };
const B = { start: "2026-10-06", end: "2027-01-03" };
const METRICS: CaseStudyMetric[] = [
  { key: "faults_solved", label: "Faults solved", value: 6, unit: "faults", window: W, source: "work_orders:x" },
  { key: "median_time_to_fix", label: "Median time to fix", value: -4, unit: "hours", before: 6, after: 2, window: W, before_window: B, source: "work_orders:x" },
];

test("transitions mirror the store", () => {
  assert.ok(canMove("draft", "sent_for_approval"));
  assert.ok(canMove("sent_for_approval", "draft"));
  assert.ok(canMove("approved", "published"));
  assert.ok(!canMove("draft", "published"));
  assert.ok(!canMove("withdrawn", "draft"));
  assert.equal(statusBadge("published").label, "Published");
});

test("only numbers a measured result carries may be written", () => {
  assert.deepEqual(numbersIn("6 to 2 hours, 1,200 parts."), ["6", "2", "1,200"]);
  assert.deepEqual(unbackedNumbers("Median time to fix fell from 6 to 2 hours (-4) in a 30 day pilot in 2027", METRICS), []);
  assert.deepEqual(unbackedNumbers("cut 67% of repair time", METRICS), []);           // (6-2)/6 = 67%
  assert.deepEqual(unbackedNumbers("saved 9 hours", METRICS), ["9"]);
});

test("metric value and window read like the PDF", () => {
  assert.equal(metricValue(METRICS[1]), "6 to 2 hours (-4)");
  assert.equal(metricValue(METRICS[0]), "6 faults");
  assert.match(windowLabel(METRICS[1]), /^Before Oct 6, 2026 to Jan 3, 2027 · after Jan 4, 2027 to Feb 2, 2027$/);
});

test("send and approval checks", () => {
  const s = { title: "Saved 9 hours", summary: "", anonymized: true, anonymized_label: "A plant", plant_display_name: null, metrics: METRICS } as unknown as CaseStudy;
  assert.match(sendChecks(s, "Dana", "")[0], /9/);
  assert.deepEqual(sendChecks({ ...s, title: "6 faults solved" }, "Dana", "dana@example.com"), []);
  assert.match(sendChecks({ ...s, title: "6 faults solved" }, "", "")[0], /approves/);
  assert.match(sendChecks({ ...s, title: "6 faults solved", anonymized: false }, "Dana", "")[0], /name the plant/);
  const ok = { approver_name: "Dana", approver_role: "Maintenance manager", quote_text: null, plant_name_approved: false };
  assert.equal(validateApproval(ok, true), null);
  assert.match(validateApproval(ok, false) ?? "", /plant's name/);
  assert.equal(validateApproval({ ...ok, plant_name_approved: true }, false), null);
});

test("offline mock: build, send, approve with own quote, never publish demo data, withdraw", () => {
  const db = seedCaseStudies();
  const page = mockCaseStudies.page(db);
  assert.equal(page.demo_data, true);
  assert.equal(page.studies.length, 0);                                               // nothing pre-made
  const pv = mockCaseStudies.preview(db, "sample-pilot");
  assert.ok(pv.shown.every((m) => m.window && m.source));
  assert.ok(pv.excluded.some((e) => /estimate/.test(e.reason)));
  const s = mockCaseStudies.create(db, "sample-pilot", { title: "6 faults solved", summary: "", anonymized_label: null });
  assert.equal(s.who, "A manufacturing plant");
  const sent = mockCaseStudies.send(db, s.id, "Dana", null);
  assert.match(sent.approval_path, /token=csa_/);
  assert.equal(mockCaseStudies.view(db, sent.token).title, "6 faults solved");
  mockCaseStudies.approve(db, sent.token, { approver_name: "Dana", approver_role: "Maintenance manager", quote_text: "It found what we missed.", plant_name_approved: false });
  assert.throws(() => mockCaseStudies.view(db, sent.token), /used, expired or withdrawn/);   // works once
  const approved = mockCaseStudies.page(db).studies[0];
  assert.equal(approved.quote_by, "Maintenance manager");
  assert.throws(() => mockCaseStudies.publish(db, s.id), /demo data/);
  assert.equal(mockCaseStudies.withdraw(db, s.id).status, "withdrawn");
});
