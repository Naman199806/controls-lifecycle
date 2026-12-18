import assert from "node:assert/strict";
import { test } from "node:test";
import { pushRecentSearch, readPinnedSearches, readRecentSearches, togglePinnedSearch, type StorageLike } from "./recent";

const mem = (): StorageLike => { const m = new Map<string, string>(); return { getItem: (k) => m.get(k) ?? null, setItem: (k, v) => void m.set(k, v) }; };

test("recent searches keep the last 8, newest first, no duplicates", () => {
  const s = mem();
  for (let i = 1; i <= 10; i++) pushRecentSearch(`query ${i}`, s);
  pushRecentSearch("QUERY 5", s);
  const r = readRecentSearches(s);
  assert.equal(r.length, 8);
  assert.equal(r[0], "QUERY 5", "the newest spelling wins");
  assert.equal(r.filter((x) => x.toLowerCase() === "query 5").length, 1);
  assert.equal(r.at(-1), "query 3");
});

test("one letter, spaces only and absurdly long text are not remembered", () => {
  const s = mem();
  pushRecentSearch("a", s); pushRecentSearch("   ", s); pushRecentSearch("x".repeat(101), s);
  assert.deepEqual(readRecentSearches(s), []);
  pushRecentSearch("  cap   press  ", s);
  assert.deepEqual(readRecentSearches(s), ["cap press"], "trimmed and single-spaced");
});

test("pinned searches toggle, stay until unpinned, and are separate from recent ones", () => {
  const s = mem();
  assert.deepEqual(togglePinnedSearch("F004", s), ["F004"]);
  assert.deepEqual(togglePinnedSearch("1756-L83E", s), ["F004", "1756-L83E"]);
  for (let i = 0; i < 12; i++) pushRecentSearch(`other ${i}`, s);
  assert.deepEqual(readPinnedSearches(s), ["F004", "1756-L83E"], "recent churn does not touch pins");
  assert.deepEqual(togglePinnedSearch("f004", s), ["1756-L83E"], "unpin ignores case");
  assert.deepEqual(togglePinnedSearch("x", s), ["1756-L83E"], "too short to pin");
});

test("corrupt storage reads as empty and never throws", () => {
  const s = mem();
  s.setItem("cl.search-queries.v1", "{oops");
  s.setItem("cl.search-pinned-queries.v1", JSON.stringify([1, null, "ok query"]));
  assert.deepEqual(readRecentSearches(s), []);
  assert.deepEqual(readPinnedSearches(s), ["ok query"]);
  assert.deepEqual(readRecentSearches(null), []);
});
