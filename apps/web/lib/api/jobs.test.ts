import { test } from "node:test";
import assert from "node:assert/strict";
import { ApiError } from "./client";
import { nextDelay, runJob, type JobClient } from "./jobs";

test("nextDelay backs off 1s -> 5s", () => {
  const seq: number[] = [];
  let d: number | undefined;
  for (let i = 0; i < 5; i++) seq.push((d = nextDelay(d)));
  assert.deepEqual(seq, [1000, 2000, 4000, 5000, 5000]);
});

function fake(states: object[], postErr?: unknown) {
  const calls: string[] = [];
  const client: JobClient = {
    async post<T>(path: string) { calls.push(`POST ${path}`); if (postErr) throw postErr; return { job_id: "j1", state: "queued" } as T; },
    async get<T>(path: string) { calls.push(`GET ${path}`); return states.shift() as T; },
  };
  return { client, calls };
}
const base = { job_id: "j1", kind: "ingest", request_id: "r-1", tenant_id: "t", created_at: "", updated_at: "" };
const noSleep = async () => {};

test("runJob polls until succeeded and reports states", async () => {
  const { client, calls } = fake([{ ...base, state: "running" }, { ...base, state: "succeeded", result: { ok: 1 } }]);
  const seen: string[] = [];
  const r = await runJob<{ ok: number }>(client, "ingest", new FormData(), { sleep: noSleep, onState: (s) => seen.push(s) });
  assert.deepEqual(r, { ok: 1 });
  assert.deepEqual(seen, ["queued", "running", "succeeded"]);
  assert.deepEqual(calls, ["POST /jobs/ingest", "GET /jobs/j1", "GET /jobs/j1"]);
});

test("runJob returns null on 404 (older API, use sync path)", async () => {
  const { client } = fake([], new ApiError("HTTP_404", "nf", 404, null));
  assert.equal(await runJob(client, "nameplate", new FormData(), { sleep: noSleep }), null);
});

test("runJob rethrows other POST errors", async () => {
  const { client } = fake([], new ApiError("UNAUTHORIZED", "no", 401, "r"));
  await assert.rejects(runJob(client, "ingest", new FormData(), { sleep: noSleep }), { code: "UNAUTHORIZED" });
});

test("failed job throws ApiError with code and request_id", async () => {
  const { client } = fake([{ ...base, state: "failed", error: { code: "PARSE_ERROR", message: "bad xml" } }]);
  await assert.rejects(runJob(client, "ingest", new FormData(), { sleep: noSleep }), (e: unknown) => {
    assert.ok(e instanceof ApiError);
    assert.equal(e.code, "PARSE_ERROR");
    assert.equal(e.requestId, "r-1");
    return true;
  });
});

test("gives up after 2 minutes", async () => {
  let t = 0;
  const states = Array.from({ length: 100 }, () => ({ ...base, state: "running" }));
  const { client } = fake(states);
  const slept: number[] = [];
  await assert.rejects(
    runJob(client, "ingest", new FormData(), { now: () => t, sleep: async (ms) => { slept.push(ms); t += ms; } }),
    { code: "JOB_TIMEOUT" },
  );
  assert.ok(slept.reduce((a, b) => a + b, 0) <= 120_000);
  assert.ok(slept.length > 20);
});

test("runJob accepts a full path for scoped uploads (POST /machines/{id}/ingest)", async () => {
  const { client, calls } = fake([{ ...base, state: "succeeded", result: { devices_upserted: 3 } }]);
  const r = await runJob<{ devices_upserted: number }>(client, "/machines/m1/ingest", new FormData(), { sleep: noSleep });
  assert.equal(r?.devices_upserted, 3);
  assert.deepEqual(calls, ["POST /machines/m1/ingest", "GET /jobs/j1"]);
});
