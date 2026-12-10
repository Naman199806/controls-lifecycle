import { test } from "node:test";
import assert from "node:assert/strict";
import { countsFrom, deckText, draftFrom, dueLabel, emptyDraft, groupByStage, matches, nextStep, toBody } from "./logic";
import { MOCK_PROSPECTS } from "./mock";
import type { Prospect } from "./types";

const base = MOCK_PROSPECTS[0];
const with_ = (over: Partial<Prospect>, links: Partial<Prospect["links"]> = {}): Prospect =>
  ({ ...base, ...over, links: { ...base.links, ...links } });

test("groups follow the pipeline order with not now last", () => {
  const groups = groupByStage(MOCK_PROSPECTS);
  const order = groups.map((g) => g.stage);
  assert.deepEqual(order, [...order].sort((a, b) =>
    ["contacted", "conversation_held", "loi_sent", "loi_signed", "pilot_live", "case_study_approved", "not_now"].indexOf(a)
    - ["contacted", "conversation_held", "loi_sent", "loi_signed", "pilot_live", "case_study_approved", "not_now"].indexOf(b)));
  assert.equal(order.at(-1), "not_now");
  assert.equal(groups.reduce((n, g) => n + g.items.length, 0), MOCK_PROSPECTS.length);
});

test("search and stage filter", () => {
  const p = with_({ organisation: "Synthetic Dairy", city: "Toledo", stage: "contacted" });
  assert.ok(matches(p, "toledo", "all"));
  assert.ok(matches(p, "", "contacted"));
  assert.ok(!matches(p, "", "loi_sent"));
  assert.ok(!matches(p, "akron", "all"));
});

test("due labels", () => {
  assert.equal(dueLabel("2026-12-09", "2026-12-09"), "Today");
  assert.equal(dueLabel("2026-12-10", "2026-12-09"), "Tomorrow");
  assert.equal(dueLabel("2026-12-14", "2026-12-09"), "In 5 days");
  assert.equal(dueLabel("2026-12-08", "2026-12-09"), "1 day overdue");
  assert.equal(dueLabel("2026-12-01", "2026-12-09"), "8 days overdue");
  assert.equal(dueLabel(null, "2026-12-09"), "");
  assert.equal(dueLabel("2026-12-09", ""), "");
});

test("deck counts come from linked records only and match the API's lines", () => {
  const items = [
    with_({ stage: "contacted", conversation_on: null }, { loi_status: null, plan_status: null, case_study_status: null }),
    with_({ stage: "conversation_held", conversation_on: "2026-12-01" }, { loi_status: null, plan_status: null, case_study_status: null }),
    with_({ stage: "loi_sent", conversation_on: null }, { loi_status: "sent", plan_status: null, case_study_status: null }),
    with_({ stage: "pilot_live", conversation_on: "2026-11-02" }, { loi_status: "signed", plan_status: "active", case_study_status: null }),
  ];
  const { counts, lines } = countsFrom(items);
  assert.deepEqual([counts.conversations_held, counts.lois_sent, counts.lois_signed, counts.pilots_live, counts.case_studies_approved], [3, 2, 1, 1, 0]);
  assert.deepEqual(lines, [
    "3 conversations held with plants and manufacturing groups",
    "2 letters of intent sent",
    "1 letter of intent signed",
    "1 pilot live",
    "0 case studies approved in writing by the plants",
  ]);
  assert.equal(deckText(lines).split("\n").length, 5);
});

test("form checks and round trip", () => {
  assert.deepEqual(toBody(emptyDraft()), { error: "Add the organisation's name." });
  assert.ok("error" in toBody({ ...emptyDraft(), organisation: "X", next_action_on: "2026-12-12" }));
  const got = toBody(draftFrom(base));
  assert.ok("body" in got);
  if ("body" in got) assert.equal(got.body.organisation, base.organisation);
});

test("every stage says what moves it on", () => {
  for (const stage of ["contacted", "conversation_held", "loi_sent", "loi_signed", "pilot_live", "case_study_approved", "not_now"] as const) {
    assert.ok(nextStep(with_({ stage })).length > 10);
  }
});
