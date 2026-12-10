/** Brief 151: cold-start handling in the web client, driven with fake timers (no network). */
import { afterEach, beforeEach, mock, test } from "node:test";
import assert from "node:assert/strict";
import { ApiError, createClient } from "./client";
import { getServerStatus, resetServerStatus, type ServerState } from "./server-status";
import {
  DOWN_MESSAGE, FIRST_CALL_TIMEOUT_MS, WAKE_BUDGET_MS, WAKING_MESSAGE, isColdSignal, resetWake, wakeProgress,
} from "./wake";

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

/** A fake host: asleep until `wakesAt` (ms of fake time). While asleep every request hangs until aborted,
 *  like Render holding the connection during boot. */
function fakeHost(wakesAt: number) {
  const calls: string[] = [];
  const fetch = ((url: string, init: RequestInit) => {
    const path = new URL(url).pathname;
    calls.push(`${init.method} ${path}`);
    if (Date.now() >= wakesAt) return Promise.resolve(path === "/health" ? json({ status: "ok" }) : json({ items: [1] }));
    return new Promise<Response>((_, reject) => {
      init.signal?.addEventListener("abort", () => reject(init.signal?.reason ?? new DOMException("aborted", "AbortError")));
    });
  }) as unknown as typeof globalThis.fetch;
  return { fetch, calls };
}

/** Advance fake time in small steps, letting promise callbacks run between them. */
async function advance(ms: number, step = 500) {
  for (let t = 0; t < ms; t += step) {
    mock.timers.tick(step);
    for (let i = 0; i < 5; i++) await new Promise((r) => setImmediate(r));
  }
}

beforeEach(() => {
  mock.timers.enable({ apis: ["setTimeout", "Date"], now: 0 });
  resetServerStatus();
  resetWake();
});
afterEach(() => {
  mock.timers.reset();
});

test("a cold host: first read times out, /health is silent, the client says waking, then retries and succeeds", async () => {
  const host = fakeHost(60_000);
  const c = createClient({ baseUrl: "http://api", fetch: host.fetch });
  const seen: ServerState[] = [];
  let done: unknown;
  let failed: unknown;
  c.get<{ items: number[] }>("/plants").then((r) => (done = r), (e) => (failed = e));

  await advance(FIRST_CALL_TIMEOUT_MS + 6_000);
  seen.push(getServerStatus().state);
  assert.equal(getServerStatus().state, "waking");
  assert.equal(getServerStatus().wakingSince !== null, true);
  assert.equal(done, undefined);

  await advance(70_000);
  assert.equal(failed, undefined, `no error for a cold start: ${String(failed)}`);
  assert.deepEqual(done, { items: [1] });
  assert.equal(getServerStatus().state, "up");
  assert.ok((getServerStatus().lastSyncAt ?? 0) >= 60_000);
  assert.equal(host.calls[0], "GET /plants");
  assert.equal(host.calls.at(-1), "GET /plants");
  assert.ok(host.calls.filter((x) => x === "GET /health").length >= 2);
  assert.deepEqual(seen, ["waking"]);
});

test("a host that never wakes ends as down with a plain message, not a generic error", async () => {
  const host = fakeHost(Number.POSITIVE_INFINITY);
  const c = createClient({ baseUrl: "http://api", fetch: host.fetch });
  let failed: unknown;
  c.get("/plants").catch((e) => (failed = e));
  await advance(FIRST_CALL_TIMEOUT_MS + WAKE_BUDGET_MS + 20_000, 1_000);
  assert.ok(failed instanceof ApiError);
  assert.equal(failed.code, "SERVER_DOWN");
  assert.equal(failed.message, DOWN_MESSAGE);
  assert.equal(getServerStatus().state, "down");
});

test("concurrent requests during a wake share one /health poll loop", async () => {
  const host = fakeHost(30_000);
  const c = createClient({ baseUrl: "http://api", fetch: host.fetch });
  const results: unknown[] = [];
  c.get("/plants").then((r) => results.push(r));
  c.get("/lines").then((r) => results.push(r));
  await advance(60_000);
  assert.equal(results.length, 2);
  // two first probes (one per request), then the shared loop: far fewer than two loops would make
  const probes = host.calls.filter((x) => x === "GET /health").length;
  assert.ok(probes <= 6, `probes: ${probes}`);
});

test("a write during a wake is not sent twice: the person is asked to send it again", async () => {
  const host = fakeHost(40_000);
  const c = createClient({ baseUrl: "http://api", fetch: host.fetch, timeoutMs: 30_000 });
  let failed: unknown;
  c.post("/jobs/ingest", { body: { a: 1 } }).catch((e) => (failed = e));
  await advance(90_000);
  assert.ok(failed instanceof ApiError);
  assert.equal(failed.code, "SERVER_WOKE");
  assert.equal(host.calls.filter((x) => x === "POST /jobs/ingest").length, 1);
  assert.equal(getServerStatus().state, "up");
});

test("a slow first read on an awake server is retried with the full timeout, without a waking banner", async () => {
  let n = 0;
  const fetch = ((url: string, init: RequestInit) => {
    const path = new URL(url).pathname;
    if (path === "/health") return Promise.resolve(json({ status: "ok" }));
    n += 1;
    if (n === 1) {
      return new Promise<Response>((_, reject) => init.signal?.addEventListener("abort", () => reject(init.signal?.reason)));
    }
    return Promise.resolve(json({ ok: true }));
  }) as unknown as typeof globalThis.fetch;
  const c = createClient({ baseUrl: "http://api", fetch });
  let done: unknown;
  c.get("/big-report").then((r) => (done = r));
  await advance(FIRST_CALL_TIMEOUT_MS + 2_000);
  assert.deepEqual(done, { ok: true });
  assert.equal(getServerStatus().state, "up");
  assert.equal(n, 2);
});

test("a real API error is passed through untouched (no wake, no retry)", async () => {
  let n = 0;
  const fetch = (async () => {
    n += 1;
    return json({ error: { code: "NOT_FOUND", message: "no such line", request_id: "r1" } }, 404);
  }) as unknown as typeof globalThis.fetch;
  const c = createClient({ baseUrl: "http://api", fetch });
  await assert.rejects(c.get("/lines/x"), { code: "NOT_FOUND" });
  assert.equal(n, 1);
  assert.equal(getServerStatus().state, "up");
});

test("once the server has answered, reads get the normal timeout (no early cut-off)", async () => {
  let calls = 0;
  const fetch = ((url: string, init: RequestInit) => {
    calls += 1;
    if (calls === 1) return Promise.resolve(json({}));
    return new Promise<Response>((resolve, reject) => {
      const t = setTimeout(() => resolve(json({ slow: true })), 20_000);
      init.signal?.addEventListener("abort", () => { clearTimeout(t); reject(init.signal?.reason); });
    });
  }) as unknown as typeof globalThis.fetch;
  const c = createClient({ baseUrl: "http://api", fetch });
  await c.get("/a").catch(() => {}); // first call answers at once
  let done: unknown;
  c.get("/slow").then((r) => (done = r));
  await advance(21_000);
  assert.deepEqual(done, { slow: true });
  assert.equal(calls, 2);
});

test("isColdSignal: timeouts, network errors and proxy 502/503/504 only", () => {
  assert.equal(isColdSignal(new ApiError("CLIENT_TIMEOUT", "t", 0, null)), true);
  assert.equal(isColdSignal(new ApiError("CLIENT_NETWORK", "n", 0, null)), true);
  assert.equal(isColdSignal(new ApiError("HTTP_502", "b", 502, null)), true);
  assert.equal(isColdSignal(new ApiError("NOT_FOUND", "x", 404, null)), false);
  assert.equal(isColdSignal(new Error("x")), false);
});

test("wakeProgress climbs over the expected minute and never reaches done", () => {
  assert.equal(wakeProgress(null, 5_000), 0);
  assert.equal(wakeProgress(0, 30_000), 0.5);
  assert.equal(wakeProgress(0, 600_000), 0.95);
  assert.match(WAKING_MESSAGE, /Waking the server, about a minute/);
});

test("after 15 quiet minutes the next read is short again: the host has probably gone back to sleep", async () => {
  let asleep = false;
  const fetch = ((url: string, init: RequestInit) => {
    if (!asleep) return Promise.resolve(json({ ok: true }));
    return new Promise<Response>((_, reject) => init.signal?.addEventListener("abort", () => reject(init.signal?.reason)));
  }) as unknown as typeof globalThis.fetch;
  const c = createClient({ baseUrl: "http://api", fetch });
  await c.get("/a");
  assert.equal(getServerStatus().state, "up");
  asleep = true;
  mock.timers.tick(16 * 60_000);
  c.get("/b").catch(() => {});
  await advance(FIRST_CALL_TIMEOUT_MS + 6_000);
  assert.equal(getServerStatus().state, "waking"); // detected after ~15 s, not after the 30 s default timeout
  assert.ok((getServerStatus().lastSyncAt ?? 0) < 16 * 60_000);
});
