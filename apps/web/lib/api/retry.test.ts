/** Brief 188: one shared retry with backoff for GET requests (no network; sleeps are injected). */
import { test } from "node:test";
import assert from "node:assert/strict";
import { ApiError, createClient } from "./client";
import { backoffMs, isRetryable } from "./retry";

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

function flaky(failures: number, how: "network" | "503" | "400") {
  const calls: string[] = [];
  const fetch = (async (url: string, init: RequestInit) => {
    calls.push(init.method!);
    if (calls.length <= failures) {
      if (how === "network") throw new TypeError("Failed to fetch");
      return how === "503" ? json({ detail: "busy" }, 503) : json({ error: { code: "BAD", message: "bad" } }, 400);
    }
    return url.endsWith("/health") ? json({ status: "ok" }) : json({ ok: true });
  }) as unknown as typeof globalThis.fetch;
  return { fetch, calls };
}

const mk = (fetch: typeof globalThis.fetch, waits: number[]) =>
  createClient({ baseUrl: "http://x", fetch, wakeOnColdStart: false, retry: { sleep: async (ms) => void waits.push(ms) } });

test("backoff grows and is capped", () => {
  assert.deepEqual([0, 1, 2, 3, 9].map(backoffMs), [400, 1200, 3600, 3600, 3600]);
});

test("isRetryable: network errors and 502/503/504 only", () => {
  assert.equal(isRetryable(new ApiError("CLIENT_NETWORK", "n", 0, null)), true);
  assert.equal(isRetryable(new ApiError("HTTP_503", "n", 503, null)), true);
  assert.equal(isRetryable(new ApiError("HTTP_400", "n", 400, null)), false);
  assert.equal(isRetryable(new ApiError("CLIENT_TIMEOUT", "n", 0, null)), false);
  assert.equal(isRetryable(new Error("x")), false);
});

test("GET retries a dropped connection and then succeeds", async () => {
  const { fetch, calls } = flaky(2, "network");
  const waits: number[] = [];
  assert.deepEqual(await mk(fetch, waits).get("/a"), { ok: true });
  assert.equal(calls.length, 3);
  assert.deepEqual(waits, [400, 1200]);
});

test("GET retries a 503 and gives up after the budget with the last error", async () => {
  const { fetch, calls } = flaky(99, "503");
  await assert.rejects(mk(fetch, []).get("/a"), (e: ApiError) => e.status === 503);
  assert.equal(calls.length, 3);
});

test("GET does not retry a 4xx", async () => {
  const { fetch, calls } = flaky(99, "400");
  await assert.rejects(mk(fetch, []).get("/a"), (e: ApiError) => e.code === "BAD");
  assert.equal(calls.length, 1);
});

test("writes are never retried", async () => {
  const { fetch, calls } = flaky(1, "network");
  await assert.rejects(mk(fetch, []).post("/a", { body: {} }), (e: ApiError) => e.code === "CLIENT_NETWORK");
  assert.equal(calls.length, 1);
});

test("an aborted GET is not retried", async () => {
  const ctrl = new AbortController();
  const calls: number[] = [];
  const fetch = (async () => { calls.push(1); ctrl.abort(); throw new TypeError("Failed to fetch"); }) as unknown as typeof globalThis.fetch;
  await assert.rejects(mk(fetch, []).get("/a", { signal: ctrl.signal }));
  assert.equal(calls.length, 1);
});
