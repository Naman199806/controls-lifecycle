import assert from "node:assert/strict";
import { test } from "node:test";
import { nudgeFor, nudgesFor, plural } from "./logic";
import { SAMPLE_USERS } from "./sample";

const [fresh, working, history] = SAMPLE_USERS;

test("plural uses the number", () => {
  assert.equal(plural(1, "day"), "1 day");
  assert.equal(plural(3, "fix", "fixes"), "3 fixes");
});

test("day 1 asks for a stop log when there is none", () => {
  const n = nudgeFor(fresh, 1);
  assert.equal(n.title, "Add your stop log");
  assert.equal(n.href, "/try/mine");
});

test("a stop log reports its age in days", () => {
  assert.equal(nudgeFor(working, 1).title, "Your stop log is 1 day old");
  assert.equal(nudgeFor(history, 1).title, "Your stop log is 4 days old");
});

test("day 3 counts fixes that are too early to judge, with the days left", () => {
  const n = nudgeFor(working, 3);
  assert.equal(n.title, "3 fixes are too early to judge");
  assert.match(n.body, /ready in 12 days/);
});

test("day 3 with no fix says so and links to log one", () => {
  assert.equal(nudgeFor(fresh, 3).title, "No fix logged yet");
});

test("day 7 names the lines whose results are ready", () => {
  const n = nudgeFor(history, 7);
  assert.equal(n.title, "Results are ready for Filler line 1, Packing line 2");
  assert.equal(n.href, "/reports");
});

test("day 7 says when the first result arrives", () => {
  assert.match(nudgeFor(working, 7).body, /ready to judge in 8 days/);
});

test("every nudge has exactly one link and a verb on it", () => {
  for (const u of SAMPLE_USERS) for (const n of nudgesFor(u)) {
    assert.match(n.href, /^\//);
    assert.match(n.cta, /^(Add|See|Log)\b/);
  }
});
