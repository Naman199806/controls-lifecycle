import assert from "node:assert/strict";
import { test } from "node:test";
import { normalizeCatalog, pushRecent, readPins, readRecent, togglePin, type StorageLike } from "./recent";
import type { SearchItem } from "./rank";

const mem = (): StorageLike => { const m = new Map<string, string>(); return { getItem: (k) => m.get(k) ?? null, setItem: (k, v) => void m.set(k, v) }; };
const item = (n: number): SearchItem => ({ kind: "machine", label: `M${n}`, href: `/machines/m${n}`, sublabel: "Line 1" });

test("recent keeps the last 8, newest first, no duplicates", () => {
  const s = mem();
  for (let i = 1; i <= 10; i++) pushRecent(item(i), s);
  pushRecent(item(5), s);
  const r = readRecent(s);
  assert.equal(r.length, 8);
  assert.equal(r[0].label, "M5");
  assert.equal(r.filter((x) => x.label === "M5").length, 1);
  assert.equal(r.at(-1)?.label, "M3");
});

test("recent ignores corrupt storage and off-site hrefs", () => {
  const s = mem();
  s.setItem("cl.search-recent.v1", "not json");
  assert.deepEqual(readRecent(s), []);
  s.setItem("cl.search-recent.v1", JSON.stringify([{ kind: "page", label: "x", href: "https://evil.example" }, item(1)]));
  assert.equal(readRecent(s).length, 1);
});

test("pins toggle on and off", () => {
  const s = mem();
  togglePin({ id: "l1", name: "Line 1" }, s);
  togglePin({ id: "l2", name: "Line 2" }, s);
  assert.deepEqual(readPins(s).map((p) => p.id), ["l1", "l2"]);
  togglePin({ id: "l1", name: "Line 1" }, s);
  assert.deepEqual(readPins(s).map((p) => p.id), ["l2"]);
});

test("catalog numbers normalize like the API", () => {
  assert.equal(normalizeCatalog("1756-enbt"), "1756ENBT");
  assert.equal(normalizeCatalog(" 1756 ENBT/A "), "1756ENBTA");
});

import { shortcutFor } from "./shortcut-keys";
test("shortcut keys: g then h/l/w, ?, /", () => {
  assert.equal(shortcutFor("h", true), "home");
  assert.equal(shortcutFor("l", true), "line");
  assert.equal(shortcutFor("w", true), "work");
  assert.equal(shortcutFor("x", true), null);
  assert.equal(shortcutFor("h", false), null);
  assert.equal(shortcutFor("?", false), "help");
  assert.equal(shortcutFor("/", false), "list-search");
});
