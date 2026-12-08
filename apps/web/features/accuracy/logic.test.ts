import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { DIRECTION_LABEL, barWidth, pct, pilotEvidenceLine, weekLabel, weekSummary } from "./logic";
import { mockAccuracy, mockCheck, mockFeedback, resetMockAnswers } from "./mock";

test("percent, bars and week labels", () => {
  assert.equal(pct(0.6667), "67%");
  assert.equal(pct(null), "—");
  assert.equal(barWidth(null), 0);
  assert.equal(barWidth(1.2), 100);
  assert.equal(barWidth(0.426), 43);
  assert.equal(weekLabel("2026-12-07"), "Dec 7");
  assert.equal(weekSummary({ period: "2026-12-07", answers: 1, rated: 0, share_right: null, share_verified: 1 }),
    "1 answer · none rated · 100% fully verified");
  assert.equal(DIRECTION_LABEL.not_enough_data, "Needs two rated weeks for a trend");
});

test("mock accuracy adds what was rated on the page to the current week", () => {
  resetMockAnswers();
  const before = mockAccuracy("l1");
  const a = mockCheck({ feature: "voice", machine_id: "m1", question: "q", answer_text: "t", citations: [{ citation: "MainProgram/Faults rung 1" }] });
  mockFeedback(a.id, "right", null);
  const after = mockAccuracy("l1");
  assert.equal(after.answers, before.answers + 1);
  assert.equal(after.right, before.right + 1);
  assert.equal(after.all_verified, before.all_verified + 1);
  assert.equal(after.trend.at(-1)!.answers, before.trend.at(-1)!.answers + 1);
  assert.equal(after.pilot_evidence.criterion, "cited_answers_verified");
  assert.match(pilotEvidenceLine(after), /^Pilot evidence: \d+(\.\d)?% of answers had every citation verified/);
  assert.equal(pilotEvidenceLine({ ...after, pilot_evidence: { ...after.pilot_evidence, value: null } }),
    "No cited answers yet: the pilot criterion has no evidence.");
});

test("the pilot criterion key matches the API", () => {
  const src = readFileSync(new URL("../../../../services/api/src/api/routes/answer_feedback.py", import.meta.url), "utf8");
  assert.match(src, /PILOT_CRITERION = "cited_answers_verified"/);
});
