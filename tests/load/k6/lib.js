// Shared k6 helpers: manifest, per-tenant credentials, tenant-isolation checks.
// The manifest comes from `python -m tests.load.datagen` (tests/load/out/manifest.json).
import { SharedArray } from 'k6/data';
import { check } from 'k6';
import { Counter } from 'k6/metrics';

export const BASE = __ENV.BASE_URL || 'http://127.0.0.1:8000';
const OUT = __ENV.OUT_DIR || '../out';

export const tenants = new SharedArray('tenants', () => JSON.parse(open(`${OUT}/manifest.json`)).tenants);

// Any response that shows another tenant's data, or any cross-tenant probe that is not a 404.
export const crossTenant = new Counter('cross_tenant_results');

export function tenantFor(vu) { return tenants[(vu - 1) % tenants.length]; }
export function otherTenant(t) {
  const i = tenants.findIndex((x) => x.tenant_id === t.tenant_id);
  return tenants[(i + 1) % tenants.length];
}

// RLS-backed routes need a user (API keys carry no owner yet), so they use the tenant's user JWT.
export function userHeaders(t, tags) {
  return { headers: { Authorization: `Bearer ${t.token}`, 'Content-Type': 'application/json' }, tags };
}
export function keyHeaders(t, tags) {
  return { headers: { 'X-API-Key': t.api_key, 'Content-Type': 'application/json' }, tags };
}

export function pick(arr) { return arr[Math.floor(Math.random() * arr.length)]; }

export function machinesOf(t) {
  const out = [];
  for (const p of t.plants) for (const l of p.lines) for (const m of l.machines)
    out.push({ ...m, line_id: l.id, plant_id: p.id, storeroom_id: p.storeroom_id });
  return out;
}

export function owns(t) {
  const ids = new Set();
  for (const p of t.plants) {
    ids.add(p.id); ids.add(p.storeroom_id);
    for (const l of p.lines) { ids.add(l.id); for (const m of l.machines) ids.add(m.id); }
  }
  return ids;
}

// Count a leak when `ok` is false; also record it as a failed check so the summary shows it.
export function assertIsolated(ok, what) {
  if (!ok) crossTenant.add(1, { what });
  check(null, { [`isolated: ${what}`]: () => ok });
}

export function json(res) {
  try { return res.json(); } catch (_) { return null; }
}
