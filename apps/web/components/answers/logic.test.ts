import { test } from "node:test";
import assert from "node:assert/strict";
import {
  CHECK_FAILED, STATUS_LABEL, answerText, asksWhatWrong, cleanCitations, feedbackProblem, openHref, orderedResults,
  summaryTone, thanksLine, wrongBeforeLine,
} from "./logic";
import { mockCheck, mockFeedback, resetMockAnswers } from "../../features/accuracy/mock";
import type { CheckResult } from "./types";

const r = (status: CheckResult["status"], open: CheckResult["open"], id = "c"): CheckResult =>
  ({ citation_id: id, kind: open.kind as CheckResult["kind"], label: id, status, message: "", rule: "R", source: "S", open });

test("status labels say could not verify in plain words", () => {
  assert.deepEqual(STATUS_LABEL, { verified: "Checked", not_verified: "Could not verify", not_checked: "Not checked" });
  assert.match(CHECK_FAILED, /^Could not verify/);
});

test("each check opens its source in one tap", () => {
  assert.equal(openHref(r("verified", { kind: "rung", program: "MainProgram", routine: "Faults", number: 3, bins: [] }), "m 1"),
    "/machines/m%201/fault-trace?routine=MainProgram%2FFaults&rung=3");
  assert.equal(openHref(r("verified", { kind: "manual", document_id: "d1", page: 12, bins: [] }), "m1"), "/machines/m1/manuals?document=d1&page=12");
  assert.equal(openHref(r("verified", { kind: "part", catalog_number: "1756-IB16", bins: ["A-03"] }), null), "/spares?catalog=1756-IB16");
  assert.equal(openHref(r("verified", { kind: "work_order", work_order: "WO-1", bins: [] }), "m1"), "/machines/m1/work-orders?wo=WO-1");
  assert.equal(openHref(r("not_checked", { kind: "other", bins: [] }), "m1"), null);
  assert.equal(openHref(r("verified", { kind: "rung", program: "P", routine: "R", bins: [] }), null), null);   // no machine
});

test("summary tone and ordering put could-not-verify first", () => {
  const ok = r("verified", { kind: "part", bins: [] }, "a"), bad = r("not_verified", { kind: "rung", bins: [] }, "b"),
    none = r("not_checked", { kind: "other", bins: [] }, "c");
  assert.equal(summaryTone({ all_verified: true, results: [ok] }), "success");
  assert.equal(summaryTone({ all_verified: false, results: [ok, bad] }), "danger");
  assert.equal(summaryTone({ all_verified: false, results: [] }), "danger");
  assert.equal(summaryTone({ all_verified: false, results: [none] }), "neutral");
  assert.deepEqual(orderedResults([none, ok, bad]).map((x) => x.citation_id), ["b", "a", "c"]);
});

test("feedback: right is sent at once, wrong and partly ask what was wrong", () => {
  assert.equal(asksWhatWrong("right"), false);
  assert.equal(asksWhatWrong("wrong"), true);
  assert.equal(asksWhatWrong("partly"), true);
  assert.equal(feedbackProblem(null, ""), "Pick right, wrong or partly right.");
  assert.equal(feedbackProblem("wrong", ""), null);
  assert.match(feedbackProblem("wrong", "x".repeat(2001)) ?? "", /under 2000/);
  assert.equal(thanksLine("wrong", "c1"), "Thanks. Marked wrong. Filed as a correction for review on the machine's knowledge page.");
  assert.equal(thanksLine("partly", null), "Thanks. Marked partly right.");
});

test("answer text and citations are trimmed for the check request", () => {
  assert.equal(answerText(["  a ", null, "", "b"]), "a\nb");
  assert.deepEqual(cleanCitations([{ id: "x", page: null, quote: "", label: "L" }]), [{ id: "x", label: "L" }]);
  assert.equal(cleanCitations(Array.from({ length: 250 }, (_, i) => ({ id: String(i) }))).length, 200);
});

test("offline mock: one bad citation, marked wrong, the same answer is not offered again", () => {
  resetMockAnswers();
  const body = { feature: "troubleshoot" as const, machine_id: "m1", question: "E-101", answer_text: "Replace motor cable.",
    citations: [{ id: "manual:d1:p20", kind: "manual", label: "Manual p.20", document_id: "d1", page: 20 },
      { citation: "MainProgram/Faults rung 3" }, { id: "part:2090-CPWM7DF-16AA10", kind: "part" }, { id: "machine:m1", kind: "machine" }] };
  const a = mockCheck(body);
  assert.deepEqual(a.results.map((x) => x.status), ["not_verified", "verified", "verified", "not_checked"]);
  assert.equal(a.results[0].message, "Could not verify: the manual has 16 pages; there is no page 20.");
  assert.equal(a.summary, "Could not verify: 1 of 3 cited sources did not check out.");
  assert.ok(a.offered && a.verify_before_acting);
  const fb = mockFeedback(a.id, "wrong", "Page 20 does not exist");
  assert.ok(fb.correction_id);
  const again = mockCheck({ ...body, question: "e-101 " });
  assert.equal(again.offered, false);
  assert.equal(wrongBeforeLine(again), 'An earlier copy of this answer was marked wrong: "Page 20 does not exist" It is hidden until you choose to see it.');
  assert.equal(mockCheck({ ...body, answer_text: "Reseat connector X3." }).offered, true);
});
