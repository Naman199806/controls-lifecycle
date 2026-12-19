/** Brief 279: the browser reporter dedupes, rate limits, scrubs and never throws. */
import { test } from "node:test";
import assert from "node:assert/strict";
import { createReporter, MAX_PER_MINUTE, type Payload } from "./report";

function setup(opts: { fail?: boolean } = {}) {
  const sent: Payload[] = [];
  let t = 1_000_000;
  const r = createReporter({
    send: async (p) => { if (opts.fail) throw new Error("offline"); sent.push(p); },
    now: () => t,
  });
  return { r, sent, tick: (ms: number) => { t += ms; } };
}

test("an error is scrubbed, templated and sent with its request id only", async () => {
  const { r, sent } = setup();
  const err = Object.assign(new TypeError("x is undefined for sam@example.test token=abc123def456"), { requestId: "req-1" });
  assert.ok(r.reportError(err, { path: "/lines/0198f2a4-7c3e-7b1a-8f00-1234567890ab/hub?token=zzz" }));
  assert.equal(await r.flush(), 1);
  const e = sent[0].errors[0];
  assert.deepEqual(Object.keys(e).sort(), ["message", "name", "path", "request_id"]);
  assert.equal(e.path, "/lines/:id/hub");
  assert.equal(e.request_id, "req-1");
  assert.ok(!JSON.stringify(sent).match(/sam@example|abc123def456|zzz/));
});

test("a bad request id is not sent", async () => {
  const { r, sent } = setup();
  r.reportError(new Error("m"), { path: "/", requestId: "bad id; drop" });
  await r.flush();
  assert.equal(sent[0].errors[0].request_id, undefined);
});

test("the same error with other numbers is reported once", () => {
  const { r } = setup();
  assert.ok(r.reportError(new Error("row 12 missing"), { path: "/a" }));
  assert.ok(!r.reportError(new Error("row 97 missing"), { path: "/a" }));
  assert.ok(r.reportError(new Error("row 97 missing"), { path: "/b" }));
});

test("a render loop cannot flood: capped per minute, then allowed again", async () => {
  const { r, tick } = setup();
  let ok = 0;
  for (let i = 0; i < 50; i++) if (r.reportError(new Error(`e${"x".repeat(i)}`), { path: "/p" })) ok++;
  assert.ok(ok <= MAX_PER_MINUTE);
  await r.flush();
  tick(61_000);
  assert.ok(r.reportError(new Error("fresh problem"), { path: "/p" }));
});

test("a failed send is silent and drops the batch", async () => {
  const { r } = setup({ fail: true });
  r.reportError(new Error("boom"), { path: "/" });
  assert.equal(await r.flush(), 0);
  assert.equal(r.pending(), 0);
});

test("nothing queued means nothing sent; timings are rounded and bad ones ignored", async () => {
  const { r, sent } = setup();
  assert.equal(await r.flush(), 0);
  r.reportTiming("/lines/42?x=1", 1234.6);
  r.reportTiming("/x", -1);
  r.reportTiming("/x", Number.NaN);
  await r.flush();
  assert.deepEqual(sent[0].timings, [{ path: "/lines/:id", ms: 1235 }]);
});

test("disabled reporter records nothing", () => {
  const r = createReporter({ send: async () => {}, enabled: () => false });
  assert.ok(!r.reportError(new Error("x")));
  assert.equal(r.pending(), 0);
});
