import { test } from "node:test";
import assert from "node:assert/strict";
import {
  activePeople, barWidth, dayLabel, failingChannels, groupLine, minutes, orderedNudges, pct, refsLine, roleLine, tryHref,
} from "./logic";
import { mockAdoption } from "./mock";

test("percent, minutes and bars", () => {
  assert.equal(pct(0.643), "64%");
  assert.equal(pct(null), "—");
  assert.equal(minutes(null), "—");
  assert.equal(minutes(0), "under 1 min");
  assert.equal(minutes(4.5), "4.5 min");
  assert.equal(minutes(3), "3 min");
  assert.equal(barWidth(1.4), 100);
  assert.equal(barWidth(null), 0);
});

test("group and role lines", () => {
  assert.equal(groupLine({ key: "Day", stops: 7, handled: 6, share: 0.857, uses: 11, median_minutes: 3 }),
    "6 of 7 stops handled · median 3 min to first use");
  assert.equal(groupLine({ key: "Night", stops: 3, handled: 0, share: 0, uses: 0, median_minutes: null }), "0 of 3 stops handled");
  assert.equal(groupLine({ key: "Day", stops: 0, handled: 0, share: null, uses: 0, median_minutes: null }), "No stops");
  assert.equal(groupLine({ key: "Day", stops: 0, handled: 0, share: null, uses: 1, median_minutes: null }), "No stops · 1 use");
  assert.equal(roleLine({ role: "operator", members: 3, active: 1, uses: 2 }), "1 of 3 used it · 2 uses");
  assert.equal(roleLine({ role: "other", members: 0, active: 1, uses: 1 }), "1 use");
  assert.equal(dayLabel("2027-01-12"), "Tue, Jan 12");
});

test("each thing to try has a place to go", () => {
  assert.equal(tryHref("show_qr", "l 1"), "/floor/labels?line=l%201");
  assert.equal(tryHref("add_chat_channel", "l1"), "/embed/setup");
  assert.equal(tryHref("check_chat_channel", "l1"), "/embed/setup");
  assert.equal(tryHref("walkthrough", "l1"), "/use-cases");
  assert.equal(tryHref("unknown", "l1"), null);
});

test("team view has no names; coaching view lists people by name, never ranked", () => {
  const team = mockAdoption("l1");
  assert.equal(team.people, null);
  assert.ok(team.nudges.every((n) => n.audience === "team"));
  const coach = mockAdoption("l1", "coaching");
  const names = coach.people!.map((p) => p.display_name);
  assert.deepEqual(names, [...names].sort((a, b) => a.localeCompare(b)));
  assert.ok(coach.people!.every((p) => !("rank" in p)));
  assert.equal(orderedNudges(coach.nudges).at(-1)!.audience, "coach");
});

test("summaries from the mock", () => {
  const a = mockAdoption("l1");
  assert.deepEqual(activePeople(a), { active: 3, members: 4 });
  assert.equal(failingChannels(a), 1);
  assert.equal(refsLine(a.nudges[0]), "Points to 3 stops in the plant's stop log");
  assert.equal(refsLine(a.nudges[1]), "Points to 3 failed tries");
});
