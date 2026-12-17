import { test } from "node:test";
import assert from "node:assert/strict";
import { isTypingTarget, matchModules } from "./nav-items";

const names = (q: string) => matchModules(q).map((i) => i.label);

test("Go to… finds Tickets by its old name too; names that start with the words first", () => {
  assert.deepEqual(names("work"), ["Tickets", "Work orders", "My work"]);
  assert.deepEqual(names("add data"), ["Connect data"]);
  assert.deepEqual(names("spares"), ["Parts"]);
  assert.equal(names("review")[0], "Weekly review");
  assert.equal(names("WORK ORD")[0], "Tickets");
  assert.deepEqual(names("orders"), ["Tickets", "Work orders"]);
  assert.equal(names("tick")[0], "Tickets");
  assert.equal(names("roi")[0], "ROI");
  assert.deepEqual(names("lines"), ["My lines", "Plant"]);
  assert.equal(names("my line")[0], "My lines");
  assert.deepEqual(names("  "), []);
  assert.deepEqual(names("zzz"), []);
});

test("the / shortcut stays out of text fields", () => {
  assert.equal(isTypingTarget({ tagName: "INPUT", type: "text" }), true);
  assert.equal(isTypingTarget({ tagName: "input" }), true);
  assert.equal(isTypingTarget({ tagName: "TEXTAREA" }), true);
  assert.equal(isTypingTarget({ tagName: "SELECT" }), true);
  assert.equal(isTypingTarget({ tagName: "DIV", isContentEditable: true }), true);
  assert.equal(isTypingTarget({ tagName: "INPUT", type: "checkbox" }), false);
  assert.equal(isTypingTarget({ tagName: "BUTTON" }), false);
  assert.equal(isTypingTarget({ tagName: "BODY" }), false);
  assert.equal(isTypingTarget(null), false);
});
