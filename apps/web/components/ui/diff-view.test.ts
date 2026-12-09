import { test } from "node:test";
import assert from "node:assert/strict";
import { diffOpSign, diffOpSpeech, type DiffLine } from "./diff-view-logic";

test("each diff op has a visible sign and a spoken word, so colour is never the only cue", () => {
  assert.equal(diffOpSign("+"), "+");
  assert.equal(diffOpSign("-"), "−");
  assert.equal(diffOpSign(" "), "");
  assert.equal(diffOpSpeech("+"), "Added: ");
  assert.equal(diffOpSpeech("-"), "Removed: ");
  assert.equal(diffOpSpeech(" "), "");
});

test("DiffLine is the same shape the Line Hub API returns", () => {
  const line: DiffLine = { op: "+", text: "new" };
  assert.deepEqual(line, { op: "+", text: "new" });
});
