/** Brief 151: a job the server could not finish after a restart, and polls held by a waking server. */
import { test } from "node:test";
import assert from "node:assert/strict";
import { INTERRUPTED_CODE, JobInterruptedError, isJobInterrupted, runJob, type JobClient } from "./jobs";

const base = { job_id: "j1", kind: "ingest", request_id: "r-1", tenant_id: "t", created_at: "", updated_at: "" };
const noSleep = async () => {};

function fake(states: object[]) {
  const calls: string[] = [];
  const client: JobClient = {
    async post<T>(path: string) { calls.push(`POST ${path}`); return { job_id: "j1", state: "queued" } as T; },
    async get<T>(path: string) { calls.push(`GET ${path}`); return states.shift() as T; },
  };
  return { client, calls };
}

test("interrupted job throws JobInterruptedError with a plain 'upload again' message", async () => {
  const { client } = fake([
    { ...base, state: "running" },
    { ...base, state: "interrupted", error: { code: "JOB_INTERRUPTED", message: "server restarted" } },
  ]);
  const seen: string[] = [];
  const err = await runJob(client, "ingest", new FormData(), { sleep: noSleep, onState: (s) => seen.push(s) })
    .then(() => null, (e) => e);
  assert.ok(isJobInterrupted(err));
  assert.ok(err instanceof JobInterruptedError);
  assert.equal(err.code, INTERRUPTED_CODE);
  assert.match(err.message, /Interrupted/);
  assert.match(err.message, /Upload again/);
  assert.equal(err.requestId, "r-1");
  assert.deepEqual(seen, ["queued", "running", "failed"]);
});

test("retry() sends the same upload again, once per click", async () => {
  const { client, calls } = fake([
    { ...base, state: "interrupted" },
    { ...base, state: "succeeded", result: { devices: 2 } },
  ]);
  const form = new FormData();
  form.append("file", new Blob(["<x/>"]), "plant.L5X");
  const err = await runJob(client, "ingest", form, { sleep: noSleep }).then(() => null, (e) => e);
  assert.ok(isJobInterrupted(err));
  assert.deepEqual(await err.retry(), { devices: 2 });
  assert.deepEqual(calls, ["POST /jobs/ingest", "GET /jobs/j1", "POST /jobs/ingest", "GET /jobs/j1"]);
});

test("a poll held by a waking server does not count against the job's 2 minutes", async () => {
  let t = 0;
  let polls = 0;
  const client: JobClient = {
    async post<T>() { return { job_id: "j1", state: "queued" } as T; },
    async get<T>() {
      polls += 1;
      if (polls === 2) t += 90_000; // the server slept: this poll waited ~90 s for it to wake
      return (polls < 4 ? { ...base, state: "running" } : { ...base, state: "succeeded", result: { ok: 1 } }) as T;
    },
  };
  const r = await runJob(client, "ingest", new FormData(), { now: () => t, sleep: async (ms) => { t += ms; } });
  assert.deepEqual(r, { ok: 1 });
});
