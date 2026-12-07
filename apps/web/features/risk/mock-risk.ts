/**
 * Offline stand-in for POST /risk/devices. Deterministic points per factor so the
 * UI can be exercised without the API; the real weights live server-side.
 */
import type {
  MachineRisk, RiskBand, RiskDevicesRequest, RiskDevicesResponse, RiskDriver, RiskFactor, RiskItemIn, RiskScore,
} from "../../lib/types";

export const MOCK_WEIGHTS_VERSION = "mock-1";

export function bandFor(score: number): RiskBand {
  if (score < 25) return "low";
  if (score < 50) return "medium";
  if (score < 75) return "high";
  return "critical";
}

function factorsFor(it: RiskItemIn): RiskFactor[] {
  const f: RiskFactor[] = [];
  const crit = it.criticality ?? 3;
  if (crit > 1) f.push({ name: "criticality", points: (crit - 1) * 6, reason: `Machine criticality ${crit} of 5.` });
  const status = (it.lifecycle_status ?? "").toLowerCase();
  if (status === "discontinued") f.push({ name: "lifecycle", points: 30, reason: "Vendor lists this part as discontinued." });
  else if (status === "active_mature" || status === "end_of_life") f.push({ name: "lifecycle", points: 15, reason: `Vendor lifecycle status is ${status}.` });
  if (it.firmware_age_years != null && it.firmware_age_years >= 5) {
    const yrs = Math.round(it.firmware_age_years);
    f.push({ name: "firmware_age", points: Math.min(15, yrs), reason: `Firmware is about ${yrs} years old.` });
  }
  if (it.match?.match_type === "no_spare") f.push({ name: "spares", points: 20, reason: "No spare in the storeroom." });
  else if (it.match?.match_type === "series_mismatch") f.push({ name: "spares", points: 10, reason: "Storeroom spare is a different series." });
  const cost = it.downtime_cost_per_hour;
  if (cost != null && cost >= 1000) {
    f.push({ name: "downtime_cost", points: cost >= 5000 ? 10 : 5, reason: `Downtime costs $${cost.toLocaleString("en-US")}/h.` });
  }
  return f.sort((a, b) => b.points - a.points);
}

export function mockRisk(req: RiskDevicesRequest): RiskDevicesResponse {
  const scores: RiskScore[] = req.items.map((it) => {
    const factors = factorsFor(it);
    const score = Math.min(100, factors.reduce((s, x) => s + x.points, 0));
    return {
      device_name: it.device.name, catalog_number: it.device.catalog_number,
      score, band: bandFor(score), factors, weights_version: MOCK_WEIGHTS_VERSION,
    };
  });
  const max = scores.reduce((m, s) => Math.max(m, s.score), 0);
  const counts: MachineRisk["counts"] = {};
  for (const s of scores) counts[s.band] = (counts[s.band] ?? 0) + 1;
  const drivers: RiskDriver[] = scores.flatMap((s) =>
    s.factors.map((x) => ({ device_name: s.device_name, factor: x.name, points: x.points, reason: x.reason })));
  drivers.sort((a, b) => b.points - a.points || a.device_name.localeCompare(b.device_name));
  return {
    scores,
    machine: {
      max_score: max, band: bandFor(max), device_count: scores.length, counts,
      top_drivers: drivers.slice(0, 5), weights_version: MOCK_WEIGHTS_VERSION,
    },
  };
}

/** Stable sort by a numeric score; rows without a score always go last. */
export function sortByRisk<T>(rows: T[], score: (r: T) => number | undefined, dir: "asc" | "desc"): T[] {
  const sign = dir === "asc" ? 1 : -1;
  return [...rows].sort((a, b) => {
    const x = score(a), y = score(b);
    if (x == null && y == null) return 0;
    if (x == null) return 1;
    if (y == null) return -1;
    return (x - y) * sign;
  });
}
