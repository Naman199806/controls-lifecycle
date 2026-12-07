// Ingest via jobs: 10 concurrent uploads of a 2,000-module L5X into machines, polled to completion.
//
//   k6 run tests/load/k6/ingest.js                 (ROUNDS=3 uploads per VU by default)
//
// ingest_job_seconds = upload accepted -> job succeeded, as a client sees it. Target p95 < 30 s.
import http from 'k6/http';
import { check, sleep } from 'k6';
import { Trend, Rate } from 'k6/metrics';
import { BASE, assertIsolated, json, machinesOf, otherTenant, tenantFor } from './lib.js';

const OUT = __ENV.OUT_DIR || '../out';
const L5X = open(`${OUT}/ingest_2000.L5X`);
const VUS = Number(__ENV.VUS || 10);
const ROUNDS = Number(__ENV.ROUNDS || 3);

const jobSeconds = new Trend('ingest_job_seconds');
const jobOk = new Rate('ingest_job_succeeded');

export const options = {
  scenarios: {
    ingest: { executor: 'per-vu-iterations', vus: VUS, iterations: ROUNDS, maxDuration: '15m' },
  },
  thresholds: {
    ingest_job_seconds: ['p(95)<30'],
    ingest_job_succeeded: ['rate==1'],
    http_req_failed: ['rate<0.001'],
    cross_tenant_results: ['count==0'],
  },
  summaryTrendStats: ['avg', 'med', 'p(90)', 'p(95)', 'max'],
};

export default function () {
  const t = tenantFor(__VU);
  // Each VU writes its own machine (VU n -> machine n of its tenant) so uploads don't overwrite each other.
  const ms = machinesOf(t);
  const m = ms[(Math.floor((__VU - 1) / 10) + 1 + __ITER * 7) % ms.length];
  const auth = { Authorization: `Bearer ${t.token}` };

  const started = Date.now();
  const res = http.post(`${BASE}/machines/${m.id}/ingest`,
    { file: http.file(L5X, 'ingest_2000.L5X', 'application/xml') },
    { headers: auth, tags: { kind: 'ingest_upload' } });
  check(res, { 'ingest accepted 202': (r) => r.status === 202 });
  const job = json(res);
  if (!job) { jobOk.add(false); return; }

  // Another tenant must not see this job.
  const o = otherTenant(t);
  const peek = http.get(`${BASE}/jobs/${job.job_id}`, {
    headers: { 'X-API-Key': o.api_key }, tags: { kind: 'probe' }, responseCallback: http.expectedStatuses(404),
  });
  assertIsolated(peek.status === 404, 'job status');

  let state = job.state; let body = null;
  while (state === 'queued' || state === 'running') {
    if (Date.now() - started > 120000) break;
    sleep(0.5);
    body = json(http.get(`${BASE}/jobs/${job.job_id}`, { headers: { 'X-API-Key': t.api_key }, tags: { kind: 'job_poll' } }));
    state = body ? body.state : 'failed';
  }
  jobSeconds.add((Date.now() - started) / 1000);
  const ok = state === 'succeeded' && body.result && body.result.devices_upserted === 2000;
  jobOk.add(ok);
  check(body, { 'ingest job succeeded with 2000 devices': () => ok });
}
