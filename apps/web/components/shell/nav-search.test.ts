import { test } from "node:test";
import assert from "node:assert/strict";
import { isTypingTarget, matchModules } from "./nav-items";

const names = (q: string) => matchModules(q).map((i) => i.label);

test("Go to… finds Work orders by name; names that start with the words first", () => {
  assert.equal(names("work")[0], "Work orders");
  assert.deepEqual(names("work"), ["Work orders", "My work"]);
  assert.equal(names("WORK ORD")[0], "Work orders");
  assert.deepEqual(names("orders"), ["Work orders"]);
  assert.equal(names("roi")[0], "ROI");
  assert.deepEqual(names("lines"), ["Plants and lines"]);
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
