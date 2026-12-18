import assert from "node:assert/strict";
import { test } from "node:test";
import { recordEntry, loadEntries, resolveDefaults, saveTemplate, loadTemplates, deleteTemplate, templatesFor, mostCommon, hintText, type Entry, type StoreLike } from "./logic";

const DAY = 86_400_000;
const NOW = Date.UTC(2026, 11, 18);
const mem = (): StoreLike => { const m = new Map<string, string>(); return { getItem: (k) => m.get(k) ?? null, setItem: (k, v) => void m.set(k, v), removeItem: (k) => void m.delete(k) }; };
const e = (by: string, daysAgo: number, values: Record<string, string>): Entry => ({ at: NOW - daysAgo * DAY, by, values });
const base = { fields: ["priority", "kind"], user: "me", now: NOW };

test("page context beats my last value and the team's usual", () => {
  const r = resolveDefaults({ ...base, context: { priority: { value: "urgent", label: "this fault" } }, entries: [e("me", 1, { priority: "low" }), e("a", 1, { priority: "high" }), e("b", 2, { priority: "high" })] });
  assert.deepEqual(r.priority, { value: "urgent", source: "context", label: "this fault" });
});
test("my last value beats the team's most common", () => {
  const r = resolveDefaults({ ...base, context: {}, entries: [e("me", 3, { priority: "low" }), e("a", 1, { priority: "high" }), e("b", 2, { priority: "high" })] });
  assert.equal(r.priority.value, "low");
  assert.equal(r.priority.source, "mine");
});
test("the newest of my entries wins", () => {
  const r = resolveDefaults({ ...base, context: {}, entries: [e("me", 5, { priority: "low" }), e("me", 1, { priority: "urgent" })] });
  assert.equal(r.priority.value, "urgent");
});
test("the team's most common value is used when I have none, within 30 days only", () => {
  const entries = [e("a", 2, { kind: "rework" }), e("b", 3, { kind: "rework" }), e("c", 4, { kind: "follow_up" }), e("d", 40, { kind: "follow_up" }), e("e", 41, { kind: "follow_up" }), e("f", 45, { kind: "follow_up" })];
  const r = resolveDefaults({ ...base, context: {}, entries });
  assert.deepEqual(r.kind, { value: "rework", source: "team", label: "team's usual" });
});
test("nothing to go on gives no default; my blank values do not count", () => {
  const r = resolveDefaults({ ...base, context: {}, entries: [e("me", 1, { priority: "" })] });
  assert.deepEqual(r, {});
});
test("same-scope entries come first: last value on this machine, then anywhere", () => {
  const entries = [e("me", 1, { priority: "low", machine: "m2" }), e("me", 9, { priority: "high", machine: "m1" })];
  const hit = resolveDefaults({ ...base, context: {}, entries, scope: { machine: "m1" } });
  assert.equal(hit.priority.value, "high"); assert.equal(hit.priority.label, "your last on this machine");
  const miss = resolveDefaults({ ...base, context: {}, entries, scope: { machine: "m9" } });
  assert.equal(miss.priority.value, "low"); assert.equal(miss.priority.label, "your last one");
});
test("ties in the team's values go to the most recent", () => {
  assert.equal(mostCommon([e("a", 5, { x: "a" }), e("b", 1, { x: "b" })], "x", NOW), "b");
});
test("hint text reads 'from: ...'", () => {
  assert.equal(hintText({ value: "1", source: "context", label: "this machine" }), "from: this machine");
});
test("recording keeps newest first, caps the list and drops entries older than 30 days", () => {
  const s = mem();
  recordEntry(s, "ticket", "me", { priority: "low" }, NOW - 40 * DAY);
  for (let i = 204; i >= 0; i--) recordEntry(s, "ticket", "me", { priority: String(i) }, NOW - i * 1000);
  const list = loadEntries(s, "ticket", NOW);
  assert.equal(list.length, 200);
  assert.equal(list[0].values.priority, "0");
  assert.ok(list.every((x) => x.at > NOW - 30 * DAY));
});
test("a broken store is read as empty", () => {
  const s = mem(); s.setItem("racklore:defaults:ticket", "{nope");
  assert.deepEqual(loadEntries(s, "ticket", NOW), []);
});
test("templates are per user; shared ones show to the team; only the owner deletes", () => {
  const s = mem();
  const mine = saveTemplate(s, "ticket", "me", "Weekly lube PM", { title: "Lube", kind: "work_order" }, false, NOW);
  saveTemplate(s, "ticket", "ann", "Ann private", { title: "x" }, false, NOW);
  saveTemplate(s, "ticket", "ann", "Ann shared", { title: "y" }, true, NOW);
  assert.deepEqual(templatesFor(loadTemplates(s, "ticket"), "me").map((t) => t.name), ["Ann shared", "Weekly lube PM"]);
  deleteTemplate(s, "ticket", "ann", mine.id);                       // not hers: nothing happens
  assert.equal(loadTemplates(s, "ticket").length, 3);
  deleteTemplate(s, "ticket", "me", mine.id);
  assert.equal(loadTemplates(s, "ticket").length, 2);
});
test("saving a template with the same name replaces my earlier one", () => {
  const s = mem();
  saveTemplate(s, "ticket", "me", "A", { title: "1" }, false, NOW);
  saveTemplate(s, "ticket", "me", "a", { title: "2" }, true, NOW);
  const all = loadTemplates(s, "ticket");
  assert.equal(all.length, 1); assert.equal(all[0].values.title, "2"); assert.equal(all[0].shared, true);
});
