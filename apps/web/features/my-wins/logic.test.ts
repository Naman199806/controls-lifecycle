import { test } from "node:test";
import assert from "node:assert/strict";
import { isQuiet, minutesText, momentText, newlyVerified, parseSeen, shiftWeek, total, weekKey, weekLabel, weekStart } from "./logic";
import type { Wins } from "./types";

const wins = (o: Partial<Wins> = {}): Wins => ({
  week: "2026-W51", start: "2026-12-14", end: "2026-12-20", personal: true, explain: "", sentence: "",
  items: [{ key: "tickets", label: "Tickets closed", count: 3, href: "/my-work" }, { key: "pm", label: "PM jobs closed", count: 0, href: null }],
  recovered_minutes_per_month: null, recovered_projects: [], ...o,
});

test("ISO weeks, Monday first, across a year end", () => {
  assert.equal(weekKey(new Date(2026, 11, 18)), "2026-W51");
  assert.equal(weekKey(new Date(2026, 11, 14)), "2026-W51");      // Monday
  assert.equal(weekKey(new Date(2026, 11, 20)), "2026-W51");      // Sunday
  assert.equal(weekKey(new Date(2027, 0, 1)), "2026-W53");        // Friday of week 53
  assert.equal(weekKey(new Date(2024, 11, 30)), "2025-W01");
});

test("week start and moving between weeks", () => {
  assert.equal(weekStart("2026-W51").toISOString().slice(0, 10), "2026-12-14");
  assert.equal(shiftWeek("2026-W51", -1), "2026-W50");
  assert.equal(shiftWeek("2026-W53", 1), "2027-W01");
  assert.equal(shiftWeek("2027-W01", -1), "2026-W53");
  assert.throws(() => weekStart("soon"));
});

test("week label reads naturally across a month", () => {
  assert.equal(weekLabel("2026-12-14", "2026-12-20"), "14 to 20 Dec 2026");
  assert.equal(weekLabel("2026-12-28", "2027-01-03"), "28 Dec to 3 Jan 2027");
});

test("a quiet week is quiet only with nothing closed and nothing recovered", () => {
  assert.equal(isQuiet(wins({ items: [] })), true);
  assert.equal(isQuiet(wins()), false);
  assert.equal(isQuiet(wins({ items: [], recovered_minutes_per_month: 30 })), false);
  assert.equal(total(wins()), 3);
});

test("moments are one calm sentence", () => {
  assert.equal(momentText("fix_verified", "Filler 2 jam", 120), "Fix verified: Filler 2 jam. About 120 minutes a month back on the line.");
  assert.equal(momentText("fix_verified", "Filler 2 jam"), "Fix verified: Filler 2 jam.");
  assert.equal(momentText("goal_hit", "Line 3 under 60 stop minutes"), "Goal reached: Line 3 under 60 stop minutes.");
  assert.ok(!/!/.test(momentText("goal_hit", "x")));
  assert.equal(minutesText(30.5), "30.5 minutes a month");
});

test("a verified fix is a moment only the first time this browser sees it", () => {
  const w = wins({ recovered_projects: [{ title: "A", href: "/projects/a", minutes_per_month: 50 }, { title: "B", href: "/projects/b", minutes_per_month: 20 }] });
  const first = newlyVerified(w, []);
  assert.equal(first.fresh.length, 2);
  const again = newlyVerified(w, first.seen);
  assert.equal(again.fresh.length, 0);
  assert.deepEqual(parseSeen("not json"), []);
  assert.deepEqual(parseSeen('["a",1]'), ["a"]);
});
