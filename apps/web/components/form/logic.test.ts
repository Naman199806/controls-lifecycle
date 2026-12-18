import assert from "node:assert/strict";
import { test } from "node:test";
import { clearDraft, draftKey, errorSummary, isDirty, loadDraft, requiredLabel, restoreText, saveDraft, validate, visibleError, type StoreLike } from "./logic";

const schema = { title: { label: "Title", required: true }, target: { label: "Target", rules: [(v: string) => (v && Number.isNaN(Number(v)) ? "Enter a number." : null)] } };
const mem = (): StoreLike & { m: Map<string, string> } => { const m = new Map<string, string>(); return { m, getItem: (k) => m.get(k) ?? null, setItem: (k, v) => void m.set(k, v), removeItem: (k) => void m.delete(k) }; };

test("validate finds required and rule errors", () => {
  assert.deepEqual(validate(schema, { title: " ", target: "x" }), { title: "Title is required.", target: "Enter a number." });
  assert.deepEqual(validate(schema, { title: "a", target: "3" }), {});
});
test("errors show after blur or submit, not while typing", () => {
  const errors = { title: "Title is required." };
  assert.equal(visibleError(errors, {}, false, "title"), null);
  assert.equal(visibleError(errors, { title: true }, false, "title"), "Title is required.");
  assert.equal(visibleError(errors, {}, true, "title"), "Title is required.");
  assert.equal(visibleError({}, { title: true }, true, "title"), null);
});
test("summary links each failing field in schema order", () => {
  const s = errorSummary("goal", { target: "Enter a number.", title: "Title is required." }, ["title", "target", "x"]);
  assert.deepEqual(s.map((i) => i.href), ["#goal-title", "#goal-target"]);
});
test("required is said in words", () => {
  assert.equal(requiredLabel("Title", true), "Title (required)");
  assert.equal(requiredLabel("Note", false), "Note (optional)");
});
test("draft saves, restores, ignores identical text and clears", () => {
  const s = mem();
  saveDraft(s, "ticket", "hello", new Date(2026, 0, 1, 10, 42).getTime());
  const d = loadDraft(s, "ticket")!;
  assert.equal(d.value, "hello");
  assert.match(restoreText(d, "en-GB"), /Restore your draft from 10:42\?/);
  assert.equal(loadDraft(s, "ticket", "hello"), null);
  saveDraft(s, "ticket", "  ");
  assert.equal(s.m.has(draftKey("ticket")), false);
  saveDraft(s, "ticket", "x"); clearDraft(s, "ticket");
  assert.equal(loadDraft(s, "ticket"), null);
});
test("corrupt draft is ignored", () => {
  const s = mem(); s.setItem(draftKey("a"), "{nope");
  assert.equal(loadDraft(s, "a"), null);
});
test("isDirty compares against the saved values", () => {
  assert.equal(isDirty({ a: "1" }, { a: "1" }), false);
  assert.equal(isDirty({ a: "1" }, { a: "2" }), true);
  assert.equal(isDirty({}, { a: "" }), false);
});
