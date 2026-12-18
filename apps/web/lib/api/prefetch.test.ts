/** Brief 260: a warmed read is used once, only while fresh, and a failed warm-up leaves nothing behind. */
import { test, beforeEach } from "node:test";
import assert from "node:assert/strict";
import { clearWarm, takeWarm, warm, warmKey, WARM_TTL_MS } from "./prefetch";

beforeEach(() => clearWarm());

test("the key ignores query order and empty values", () => {
  assert.equal(warmKey("/tickets/1"), "/tickets/1");
  assert.equal(warmKey("/x", { b: 2, a: 1, c: undefined }), "/x?a=1&b=2");
});

test("a warm read is handed over once", async () => {
  warm("/t/1", async () => ({ id: 1 }), 1000);
  assert.deepEqual(await takeWarm("/t/1", 1500), { id: 1 });
  assert.equal(takeWarm("/t/1", 1500), undefined);
});

test("hovering twice sends one request", () => {
  let calls = 0;
  const load = async () => { calls++; return 1; };
  warm("/t/2", load, 1000); warm("/t/2", load, 2000);
  assert.equal(calls, 1);
  warm("/t/2", load, 1000 + WARM_TTL_MS + 1);   // stale: asked again
  assert.equal(calls, 2);
});

test("a stale answer is not used", () => {
  warm("/t/3", async () => 1, 1000);
  assert.equal(takeWarm("/t/3", 1000 + WARM_TTL_MS + 1), undefined);
});

test("a failed warm-up is forgotten", async () => {
  warm("/t/4", async () => { throw new Error("500"); }, 1000);
  await new Promise((r) => setTimeout(r, 5));
  assert.equal(takeWarm("/t/4", 1001), undefined);
});
