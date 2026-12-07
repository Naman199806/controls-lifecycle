// Mixed read/compute load: lists with pagination, gets, machine coverage, 300-device risk,
// verdicts, copilot (AI_PROVIDER=fake). Every scenario asserts tenant isolation.
//
//   k6 run tests/load/k6/api.js                       (from the repo root, API on :8000)
//   k6 run -e RATE=2 -e DURATION=3m tests/load/k6/api.js
//
// RATE scales every arrival rate (iterations/s); DURATION is per scenario (they run together).
import http from 'k6/http';
import { check } from 'k6';
import { Trend } from 'k6/metrics';
import {
  BASE, assertIsolated, json, keyHeaders, machinesOf, otherTenant, owns, pick, tenantFor, userHeaders,
} from './lib.js';

const OUT = __ENV.OUT_DIR || '../out';
const RATE = Number(__ENV.RATE || 1);
const DURATION = __ENV.DURATION || '2m';
const RISK = open(`${OUT}/risk_300.json`);
const VERDICT = open(`${OUT}/verdict.json`);
const COPILOT = open(`${OUT}/copilot.json`);

const pagesWalked = new Trend('device_pages_walked');

function scenario(exec, rate, vus) {
  return {
    executor: 'constant-arrival-rate', exec, rate: Math.max(1, Math.round(rate * RATE)), timeUnit: '1s',
    duration: DURATION, preAllocatedVUs: vus, maxVUs: vus * 4,
  };
}

export const options = {
  scenarios: {
    lists: scenario('lists', 20, 20),
    gets: scenario('gets', 20, 20),
    coverage: scenario('coverage', 3, 10),
    risk: scenario('risk', 3, 10),
    verdict: scenario('verdict', 10, 10),
    copilot: scenario('copilot', 2, 10),
    probes: scenario('probes', 5, 5),
  },
  thresholds: {
    'http_req_duration{kind:list}': ['p(95)<300'],
    'http_req_duration{kind:get}': ['p(95)<300'],
    'http_req_duration{kind:coverage}': ['p(95)<800'],
    'http_req_duration{kind:risk}': ['p(95)<800'],
    'http_req_duration{kind:verdict}': ['p(95)<300'],
    http_req_failed: ['rate<0.001'],
    cross_tenant_results: ['count==0'],
    checks: ['rate>0.999'],
  },
  summaryTrendStats: ['avg', 'med', 'p(90)', 'p(95)', 'p(99)', 'max'],
};

let mine = null;
function ctx() {
  if (mine === null) {
    const t = tenantFor(__VU);
    mine = { t, ids: owns(t), machines: machinesOf(t) };
  }
  return mine;
}

// GET /plants -> /plants/{id}/lines -> /lines/{id}/machines, then walk every device page of a machine.
export function lists() {
  const { t, ids, machines } = ctx();
  const tag = (name) => userHeaders(t, { kind: 'list', name });
  const plants = json(http.get(`${BASE}/plants?limit=50`, tag('plants')));
  check(plants, { 'plants listed': (p) => p && p.items.length === t.plants.length });
  assertIsolated(plants && plants.items.every((p) => ids.has(p.id)), 'plants');

  const plant = pick(t.plants);
  const lines = json(http.get(`${BASE}/plants/${plant.id}/lines?limit=50`, tag('lines')));
  assertIsolated(lines && lines.items.every((l) => ids.has(l.id) && l.plant_id === plant.id), 'lines');

  const line = pick(plant.lines);
  const ms = json(http.get(`${BASE}/lines/${line.id}/machines?limit=50`, tag('machines')));
  assertIsolated(ms && ms.items.every((m) => ids.has(m.id) && m.line_id === line.id), 'machines');

  const m = pick(machines);
  let cursor = null; let pages = 0; let seen = 0; let ok = true;
  do {
    const q = cursor ? `&cursor=${encodeURIComponent(cursor)}` : '';
    const page = json(http.get(`${BASE}/machines/${m.id}/devices?limit=50${q}`, tag('devices')));
    if (!page) { ok = false; break; }
    ok = ok && page.items.every((d) => d.machine_id === m.id);
    seen += page.items.length; cursor = page.next_cursor; pages += 1;
  } while (cursor && pages < 20);
  pagesWalked.add(pages);
  assertIsolated(ok, 'devices');
  check(seen, { 'all device pages walked': (n) => n === m.devices });
}

export function gets() {
  const { t, machines } = ctx();
  const m = pick(machines);
  const got = json(http.get(`${BASE}/machines/${m.id}`, userHeaders(t, { kind: 'get', name: 'machine' })));
  assertIsolated(got && got.id === m.id && got.line_id === m.line_id, 'machine get');
  const id = pick(m.device_ids);
  const d = json(http.get(`${BASE}/devices/${id}`, userHeaders(t, { kind: 'get', name: 'device' })));
  assertIsolated(d && d.id === id && d.machine_id === m.id, 'device get');
}

export function coverage() {
  const { t, machines } = ctx();
  // One in four calls hits the 300-device machine; the rest a ~110-device machine.
  const m = Math.random() < 0.25 ? machines.find((x) => x.id === t.heavy_machine_id) : pick(machines);
  const res = http.get(`${BASE}/machines/${m.id}/coverage?storeroom_id=${m.storeroom_id}`,
    userHeaders(t, { kind: 'coverage', name: m.devices >= 300 ? 'coverage_300' : 'coverage_110' }));
  const body = json(res);
  check(res, { 'coverage 200': (r) => r.status === 200 });
  assertIsolated(body && body.matches.length === m.devices, 'coverage');
}

export function risk() {
  const t = tenantFor(__VU);
  const res = http.post(`${BASE}/risk/devices`, RISK, keyHeaders(t, { kind: 'risk', name: 'risk_300' }));
  const body = json(res);
  check(body, { 'risk scored 300': (b) => b && b.scores.length === 300 && b.machine });
}

export function verdict() {
  const t = tenantFor(__VU);
  const res = http.post(`${BASE}/verdict`, VERDICT, keyHeaders(t, { kind: 'verdict', name: 'verdict' }));
  check(res, { 'verdict 200': (r) => r.status === 200 && !!json(r).result });
}

export function copilot() {
  const t = tenantFor(__VU);
  const res = http.post(`${BASE}/copilot/ask`, COPILOT, keyHeaders(t, { kind: 'copilot', name: 'copilot' }));
  check(res, { 'copilot answered': (r) => r.status === 200 && json(r).tool_calls_made.length === 1 });
}

// Another tenant's ids with this tenant's credentials must be 404, never data.
export function probes() {
  const { t } = ctx();
  const o = otherTenant(t);
  const om = pick(machinesOf(o));
  const p = { ...userHeaders(t, { kind: 'probe', name: 'cross_tenant' }), responseCallback: http.expectedStatuses(404) };
  assertIsolated(http.get(`${BASE}/machines/${om.id}`, p).status === 404, 'probe machine');
  assertIsolated(http.get(`${BASE}/machines/${om.id}/devices`, p).status === 404, 'probe devices');
  assertIsolated(http.get(`${BASE}/devices/${om.device_ids[0]}`, p).status === 404, 'probe device');
  assertIsolated(http.get(`${BASE}/plants/${o.plants[0].id}/lines`, p).status === 404, 'probe lines');
  const cov = http.get(`${BASE}/machines/${om.id}/coverage?storeroom_id=${o.plants[0].storeroom_id}`, p);
  assertIsolated(cov.status === 404, 'probe coverage');
}
