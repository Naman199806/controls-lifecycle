import { test } from "node:test";
import assert from "node:assert/strict";
import {
  clockLine, isReviewToken, itReviewUrl, pilotClock, reviewBadge, stageSteps, validateAsk, validateDecision, validateEmail,
  visiblePrices,
} from "./logic";
import { CHECKLIST, MOCK_LINK, mockItReview, mockPublicReview, PERMISSIONS } from "./mock-it-review";
import { MESSAGING, mockPlans, seedPlans } from "./mock-plans";

const PLANT = { id: "p1", name: "Plant North", lines: [{ id: "l1", name: "Filler line 1" }, { id: "l2", name: "Line 2" }] };
const clock = (today: string, o: Partial<Parameters<typeof pilotClock>[0]> = {}) =>
  pilotClock({ planId: "x", planStatus: "active", review: "approved", clockStart: "2027-01-04", today, ...o });

test("no clock until IT approves (mirrors rules.pricing.pilot_clock)", () => {
  for (const [review, stage] of [[null, "proposed"], ["not_started", "proposed"], ["pack_sent", "it_review"], ["questions", "it_review"], ["declined", "it_review"]] as const) {
    const c = clock("2027-03-01", { planStatus: "proposed", review, clockStart: null });
    assert.equal(c.stage, stage);
    assert.equal(c.clock_started, false);
    assert.equal(c.days_left, null);
    assert.equal(clockLine(c), "Clock not started");
  }
});

test("day 1 is the approval day; results on day 25; decision after day 30 (same examples as the rules tests)", () => {
  const c = clock("2027-01-04");
  assert.deepEqual([c.stage, c.start, c.end, c.results_due, c.day, c.days_left], ["active", "2027-01-04", "2027-02-02", "2027-01-28", 1, 30]);
  assert.match(c.message, /30 days left/);
  assert.deepEqual([clock("2027-01-27").stage, clock("2027-01-27").day, clock("2027-01-27").days_left], ["active", 24, 7]);
  assert.deepEqual([clock("2027-01-28").stage, clock("2027-01-28").day, clock("2027-01-28").days_left], ["results", 25, 6]);
  assert.deepEqual([clock("2027-02-02").stage, clock("2027-02-02").days_left], ["results", 1]);
  assert.deepEqual([clock("2027-02-03").stage, clock("2027-02-03").days_left], ["decision", 0]);
  assert.equal(clockLine(clock("2027-01-28")), "Day 25 of 30 · 6 days left");
  assert.equal(clock("2027-01-04").budget_year_start, "2028-01-01");
  assert.equal(clock("2027-01-04", { fiscalMonth: 4 }).budget_year_start, "2027-04-01");
  assert.equal(clock("2027-01-10", { planStatus: "cancelled" }).stage, "cancelled");
});

test("stage steps mark done, current and to do", () => {
  assert.deepEqual(stageSteps("active").map((s) => s.state), ["done", "done", "current", "todo", "todo"]);
  assert.deepEqual(stageSteps("cancelled").map((s) => s.state), ["todo", "todo", "todo", "todo", "todo"]);
  assert.equal(reviewBadge("questions").label, "Questions open");
  assert.equal(reviewBadge(null).label, "Not sent");
});

test("plant pricing is shown only after the pilot", () => {
  const prices = [{ kind: "pilot" }, { kind: "line" }, { kind: "plant" }];
  assert.deepEqual(visiblePrices(prices, clock("2027-01-28")).map((p) => p.kind), ["pilot", "line"]);
  assert.deepEqual(visiblePrices(prices, null).map((p) => p.kind), ["pilot", "line"]);
  assert.deepEqual(visiblePrices(prices, clock("2027-02-03")).map((p) => p.kind), ["pilot", "line", "plant"]);
  assert.match(MESSAGING[1], /plant pricing after your pilot/);
  assert.doesNotMatch(MESSAGING.join(" "), /\$12,000|capped/);
});

test("form checks for the reviewer and the admin", () => {
  assert.match(validateAsk("", "Ida")!, /question/);
  assert.match(validateAsk("Q?", "")!, /name/);
  assert.match(validateAsk("Q?", "Ida", "nope")!, /email/);
  assert.equal(validateAsk("Q?", "Ida", "ida@plant.example"), null);
  const all = CHECKLIST.map((c) => c.key);
  assert.match(validateDecision("approved", "Ida", "", all.slice(1), all)!, /every checklist item/);
  assert.equal(validateDecision("approved", "Ida", "", all, all), null);
  assert.match(validateDecision("declined", "Ida", " ", [], all)!, /why/);
  assert.match(validateDecision("approved", " ", "", all, all)!, /name/);
  assert.equal(validateEmail(""), null);
  assert.equal(itReviewUrl("https://app.example/", "/it-review/abc"), "https://app.example/it-review/abc");
  assert.equal(isReviewToken(`${"a".repeat(32)}.1799999999.${"b".repeat(64)}`), true);
  assert.equal(isReviewToken("nope"), false);
});

test("read-only proof covers each source with what we never do", () => {
  assert.deepEqual(PERMISSIONS.map((p) => p.source), ["File upload", "OPC UA", "SQL database", "Historian (PI Web API, Canary)"]);
  assert.ok(PERMISSIONS.every((p) => p.we_never.length > 0));
});

test("offline: seeded pilot was approved by IT, and its clock is at day 25", () => {
  const db = seedPlans("2026-11-26");
  const page = mockPlans.plantPlan(db, PLANT);
  const a = mockItReview.get(db, page.current!.id);
  assert.equal(a.review?.status, "approved");
  assert.equal(a.questions.length, 2);
  assert.deepEqual([a.clock.stage, a.clock.day, a.clock.days_left], ["results", 25, 6]);
  assert.throws(() => mockItReview.send(db, page.current!.id, {}), /already approved/);
});

test("offline: a new pilot waits for IT, the admin answers, no-review-needed starts the clock", () => {
  const db = seedPlans("2027-02-10");
  const other = { id: "p2", name: "Plant South", lines: [{ id: "s1", name: "Press line" }] };
  db.seeded.add(other.id);
  const d = mockPlans.startPilot(db, other, { line_id: "s1", fiscal_year_start_month: 1,
    criteria: [{ key: "line_live_hours" }, { key: "stop_hours_avoided" }] });
  const sent = mockItReview.send(db, d.plan.id, { reviewer_email: "ida@plant.example" });
  assert.equal(sent.link, MOCK_LINK);
  assert.deepEqual([sent.clock.stage, sent.clock.clock_started], ["it_review", false]);
  assert.equal(mockItReview.stop(db, d.plan.id).link, null);
  const on = mockItReview.notNeeded(db, d.plan.id, { by_name: "Pat Admin" });
  assert.deepEqual([on.review?.not_needed, on.clock.stage, on.clock.start, on.clock.days_left], [true, "active", "2027-02-10", 30]);
});

test("offline reviewer page: ask, then approve with every item ticked", () => {
  mockPublicReview.reset();
  const v = mockPublicReview.get();
  assert.equal(v.status, "questions");
  assert.equal(v.questions.filter((q) => !q.answer).length, 1);
  const asked = mockPublicReview.ask({ question: "Where are backups kept?", name: "Ida" });
  assert.equal(asked.questions.length, 3);
  assert.throws(() => mockPublicReview.decide({ decision: "approved", name: "Ida", checklist: [] }), /checklist/);
  const ok = mockPublicReview.decide({ decision: "approved", name: "Ida", checklist: CHECKLIST.map((c) => c.key) });
  assert.equal(ok.status, "approved");
  assert.throws(() => mockPublicReview.ask({ question: "Late?", name: "Ida" }), /approved/);
  assert.doesNotMatch(JSON.stringify(ok), /asked_by_email|@plant/);
  mockPublicReview.reset();
});
