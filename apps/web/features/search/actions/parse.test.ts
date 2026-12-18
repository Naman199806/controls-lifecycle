import { test } from "node:test";
import assert from "node:assert/strict";
import { matchPlace, matchVerb, parseCommand, shorthand } from "./parse";
import { ACTION_VERBS } from "./registry";

const lines = [{ id: "line-3", name: "Filler line 3" }, { id: "line-4", name: "Line 4" }, { id: "l5a", name: "Pack line 5" }, { id: "l5b", name: "Press line 5" }];
const machines = [
  { id: "m-conv", name: "Conveyor 2", lineId: "line-3" },
  { id: "m-cap", name: "Capper SC-400", lineId: "line-4" },
];

test("shorthand: first letters, trailing number whole", () => {
  assert.equal(shorthand("Filler line 3"), "fl3");
  assert.equal(shorthand("Line 4"), "l4");
  assert.equal(shorthand("Capper SC-400"), "cs400");
});

test("a place matches by full name or short form, never when ambiguous", () => {
  assert.equal(matchPlace("filler line 3", lines)?.id, "line-3");
  assert.equal(matchPlace("L4", lines)?.id, "line-4");
  assert.equal(matchPlace("l5", lines), null);
  assert.equal(matchPlace("", lines), null);
});

test("the longest verb wins", () => {
  assert.equal(matchVerb("new ticket jam", ACTION_VERBS)?.actionId, "new-ticket");
  assert.deepEqual(matchVerb("new ticket jam", ACTION_VERBS)?.rest, ["jam"]);
  assert.equal(matchVerb("assign to me", ACTION_VERBS)?.actionId, "assign-me");
  assert.equal(matchVerb("jam ticket", ACTION_VERBS), null);
});

test("ticket L4 conveyor jam: line and title", () => {
  const p = parseCommand("ticket L4 conveyor jam", ACTION_VERBS, lines, machines)!;
  assert.equal(p.actionId, "new-ticket");
  assert.equal(p.lineId, "line-4");
  assert.equal(p.machineId, null);
  assert.equal(p.title, "conveyor jam");
});

test("a machine implies its line, and 'on' before it is dropped", () => {
  const p = parseCommand("downtime jam on Conveyor 2", ACTION_VERBS, lines, machines)!;
  assert.equal(p.machineId, "m-conv");
  assert.equal(p.lineId, "line-3");
  assert.equal(p.title, "jam");
});

test("no match leaves everything in the title; an unknown verb parses nothing", () => {
  const p = parseCommand("ticket belt slipping", ACTION_VERBS, lines, machines)!;
  assert.equal(p.lineId, null);
  assert.equal(p.title, "belt slipping");
  assert.equal(parseCommand("belt slipping", ACTION_VERBS, lines, machines), null);
});
