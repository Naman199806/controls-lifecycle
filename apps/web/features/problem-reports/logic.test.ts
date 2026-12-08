import { test } from "node:test";
import assert from "node:assert/strict";
import { DEMO_APPROVED_3D, DEMO_DRAFT_8D, DEMO_REVIEW_8D, DEMO_SUGGESTIONS, DEMO_WORKING_8D } from "./demo-data";
import {
  addSuggestion, contentOf, disciplineDone, evidenceHref, fieldOrigin, groupCauses, issuesFor, promoteCause, rcaIssues,
  recurrenceText, sameContent, setCause, statusActions,
} from "./logic";

test("field origin: AI or record while unchanged, the person once edited", () => {
  const r = DEMO_DRAFT_8D;
  const what = r.disciplines.D2.text.what;
  assert.equal(fieldOrigin(r, "D2", "what", what), "ai");
  assert.equal(fieldOrigin(r, "D2", "where", r.disciplines.D2.text.where), "record");
  assert.equal(fieldOrigin(r, "D2", "what", what + " (edited)"), "person");
  assert.equal(fieldOrigin(r, "D2", "what", "  "), null);
});

test("issues are routed to their discipline and to the root cause tools", () => {
  const issues = DEMO_DRAFT_8D.check.issues;
  assert.ok(issuesFor(issues, "D1").some((i) => i.code === "missing_team"));
  assert.ok(rcaIssues(issues).some((i) => i.code === "no_root_cause"));
  const d1 = DEMO_DRAFT_8D.layout.find((d) => d.key === "D1")!;
  assert.equal(disciplineDone(d1, issues), false);
  assert.equal(disciplineDone(d1, DEMO_REVIEW_8D.check.issues), true);
  assert.ok(rcaIssues(DEMO_WORKING_8D.check.issues).some((i) => i.code === "root_cause_without_evidence"));
});

test("suggestions go into the fishbone as suggested, once; accept and promote", () => {
  const base = { ...DEMO_DRAFT_8D.rca };
  const s = DEMO_SUGGESTIONS.suggestions[0];
  const one = addSuggestion(base, s);
  assert.equal(one.fishbone.causes.length, base.fishbone.causes.length + 1);
  assert.equal(one.fishbone.causes.at(-1)!.status, "suggested");
  assert.equal(addSuggestion(one, s), one);
  const accepted = setCause(one, s.id, { status: "accepted" });
  assert.equal(accepted.fishbone.causes.at(-1)!.status, "accepted");
  const promoted = promoteCause(accepted, s.id);
  assert.equal(promoted.root_causes.at(-1)!.statement, s.text);
  assert.deepEqual(promoted.root_causes.at(-1)!.evidence, s.evidence);
  assert.equal(promoteCause(promoted, s.id), promoted);
  const grouped = groupCauses(DEMO_REVIEW_8D.rca.fishbone.causes);
  assert.deepEqual(Object.keys(grouped), ["man", "machine", "method", "material", "measurement", "environment"]);
  assert.equal(grouped.material.length, 1);
});

test("status actions follow the review flow", () => {
  assert.deepEqual(statusActions(DEMO_DRAFT_8D).map((a) => a.to), ["in_review"]);
  assert.deepEqual(statusActions(DEMO_REVIEW_8D).map((a) => [a.to, a.needsReason]), [["approved", false], ["draft", true]]);
  assert.deepEqual(statusActions(DEMO_APPROVED_3D).map((a) => a.label), ["Reopen as new version"]);
});

test("content copies compare by value; recurrence and evidence links", () => {
  const a = contentOf(DEMO_DRAFT_8D);
  assert.ok(sameContent(a, contentOf(DEMO_DRAFT_8D)));
  a.disciplines.D0.text.plan = "x";
  assert.ok(!sameContent(a, contentOf(DEMO_DRAFT_8D)));
  assert.match(recurrenceText(DEMO_DRAFT_8D) ?? "", /Seen 1 time/);
  assert.equal(recurrenceText(DEMO_APPROVED_3D), null);
  assert.equal(evidenceHref({ kind: "event", ref: "e 1", label: "" }, "inc-1"), "/incidents/inc-1#ev-e%201");
  assert.equal(evidenceHref({ kind: "part", ref: "VC-40", label: "" }, "inc-1"), null);
});
