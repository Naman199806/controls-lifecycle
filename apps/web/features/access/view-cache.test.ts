import { test } from "node:test";
import assert from "node:assert/strict";
import type { AccessView } from "./logic";
import { createViewCache } from "./view-cache";

const view = (userId: string) => ({ userId, admin: false, department: null, level: "individual", pages: {}, departments: {}, departmentIds: {}, visiblePeople: null, adminName: "A" }) as AccessView;

function memory() {
  const m = new Map<string, string>();
  return { getItem: (k: string) => m.get(k) ?? null, setItem: (k: string, v: string) => { m.set(k, v); } };
}

test("a fetched view is kept for the session and read back with a stable reference", async () => {
  const store = memory();
  const first = createViewCache(async () => view("u1"), () => store);
  assert.equal(first.read("u1:t1"), null);
  await first.load("u1:t1");
  assert.equal(first.read("u1:t1"), first.read("u1:t1"));
  const reloaded = createViewCache(async () => view("never"), () => store);      // a new page load, same tab
  assert.equal(reloaded.read("u1:t1")?.userId, "u1");
  assert.equal(reloaded.read("u1:t2"), null, "another company never sees it");
});

test("loads in flight are shared, and listeners hear the answer", async () => {
  let calls = 0, heard = 0;
  const cache = createViewCache(async () => { calls++; return view("u1"); }, () => null);
  cache.subscribe(() => { heard++; });
  await Promise.all([cache.load("a"), cache.load("a")]);
  assert.equal(calls, 1);
  assert.equal(heard, 1);
});

test("a failed refresh keeps the cached view, and broken storage is ignored", async () => {
  let fail = false;
  const cache = createViewCache(async () => { if (fail) throw new Error("down"); return view("u1"); },
    () => ({ getItem: () => "{not json", setItem: () => { throw new Error("full"); } }));
  await cache.load("a");
  fail = true;
  await assert.rejects(cache.load("a"));
  assert.equal(cache.read("a")?.userId, "u1");
  assert.equal(cache.read("b"), null);
});

test("one question for a page, and the next page asks again, so a changed role is followed (brief 386)", async () => {
  let asked = 0;
  const c = createViewCache(async () => view(`answer ${++asked}`), () => null);
  const [a, b] = await Promise.all([c.forPage("u1:t1", "/tickets"), c.forPage("u1:t1", "/tickets")]);
  assert.deepEqual([asked, a.userId, b.userId], [1, "answer 1", "answer 1"]);
  await c.forPage("u1:t1", "/tickets");
  assert.equal(asked, 1);
  assert.equal((await c.forPage("u1:t1", "/plants")).userId, "answer 2");
  assert.equal((await c.forPage("u1:t1", "/plants", true)).userId, "answer 3");
  assert.equal((await c.forPage("u2:t1", "/plants")).userId, "answer 4");
});

test("a question that was not answered is asked again", async () => {
  let asked = 0;
  const c = createViewCache(async () => { if (++asked === 1) throw new Error("down"); return view("u1"); }, () => null);
  await assert.rejects(c.forPage("u1:t1", "/x"));
  assert.equal((await c.forPage("u1:t1", "/x")).userId, "u1");
});
