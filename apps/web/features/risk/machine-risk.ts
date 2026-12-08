/**
 * The whole machine's own risk (brief 70): a compressor, robot, CNC or instrument scored as one unit
 * from its model's lifecycle, its key spare parts, failure history and criticality.
 *
 * With the API this is the saved score from GET /machines/{id}/risk (`equipment`), computed by the
 * rules engine on refresh. Offline, `mockEquipmentRisk` stands in with the same default weights and a
 * small synthetic key-parts table, labelled sample data wherever shown. A planning signal only: nothing
 * here says a part or machine is compatible or safe to install.
 */
import { toLifecycleStatus, type LifecycleStatus } from "../../components/ui/lifecycle";
import { assetLifecycle } from "../plants/equipment";
import type { components } from "../../lib/api/schema";
import type { Machine, RiskBand, RiskFactor } from "../../lib/types";
import { bandFor, MOCK_WEIGHTS_VERSION } from "./mock-risk";

export type EquipmentRisk = components["schemas"]["EquipmentRiskOut"];
export type KeyPart = components["schemas"]["KeyPartOut"];
export type SavedMachineRisk = components["schemas"]["MachineRiskOut"];

/** Categories scored through their devices only (mirrors api.routes.risk.NO_OWN_SCORE). */
const NO_OWN_SCORE = new Set(["plc_cell", "other"]);

export function hasOwnScore(m: Pick<Machine, "model" | "category">): boolean {
  if ((m.model ?? "").trim()) return true;
  return !NO_OWN_SCORE.has((m.category ?? "other").trim().toLowerCase());
}

/** The machine's own lifecycle status from its saved score; unknown when it has none. */
export function ownLifecycle(r: Pick<EquipmentRisk, "lifecycle_status"> | null | undefined): LifecycleStatus {
  return toLifecycleStatus(r?.lifecycle_status);
}

/* ---------- offline sample data ---------- */

interface MockPart { catalog_number: string; description: string; status: LifecycleStatus; qty: number }

/** Synthetic key spare parts per machine model (mock mode only; not vendor data). */
export const MOCK_KEY_PARTS: Record<string, MockPart[]> = {
  "GA37": [
    { catalog_number: "AC-FLT-0001", description: "Air filter element", status: "active", qty: 2 },
    { catalog_number: "AC-SEP-0002", description: "Oil separator", status: "discontinued", qty: 0 },
    { catalog_number: "AC-MPV-0003", description: "Minimum pressure valve", status: "end_of_life", qty: 0 },
  ],
  "R-2000iC/165F": [
    { catalog_number: "RB-RVR-0101", description: "J2 axis reducer", status: "active_mature", qty: 0 },
    { catalog_number: "RB-BAT-0102", description: "Encoder backup battery pack", status: "active", qty: 4 },
  ],
  "VF-2": [
    { catalog_number: "CN-SPN-0201", description: "Spindle cartridge", status: "end_of_life", qty: 0 },
    { catalog_number: "CN-DRB-0202", description: "Drawbar assembly", status: "active", qty: 1 },
  ],
  "Tensor ST": [
    { catalog_number: "TT-CTL-0301", description: "Tool controller board", status: "unknown", qty: 0 },
  ],
  "Crysta-Apex S": [
    { catalog_number: "MM-PRB-0401", description: "Touch probe", status: "active", qty: 1 },
  ],
};

/** Synthetic failure work orders per machine model in the last 24 months (mock mode only). */
export const MOCK_FAILURES: Record<string, { failures: number; minutes: number }> = {
  "GA37": { failures: 3, minutes: 900 },
  "VF-2": { failures: 1, minutes: 480 },
};

// Default weights (packages/rules/data/risk_weights.yml, equipment section) mirrored for the offline demo.
const LIFECYCLE_POINTS: Record<LifecycleStatus, number> = {
  active: 0, active_mature: 10, end_of_life: 30, discontinued: 45, unknown: 15,
};
const CRITICALITY: Record<number, number> = { 1: 0.6, 2: 0.8, 3: 1.0, 4: 1.2, 5: 1.4 };
const KEY_PARTS_MAX = 30;

function partPoints(p: MockPart): number {
  const gone = p.status === "end_of_life" || p.status === "discontinued";
  if (gone) return p.qty > 0 ? 3 : 10;
  return p.qty > 0 ? 0 : 5;
}

const label = (s: LifecycleStatus) => s.replace(/_/g, " ");

/** Offline stand-in for the saved machine score; null for machines scored through their devices only. */
export function mockEquipmentRisk(m: Machine): EquipmentRisk | null {
  if (!hasOwnScore(m)) return null;
  const own = assetLifecycle(m, true);
  const status: LifecycleStatus = own?.status ?? "unknown";
  const model = (m.model ?? "").trim();
  const factors: RiskFactor[] = [{
    name: "lifecycle", points: LIFECYCLE_POINTS[status],
    reason: status === "unknown" ? "machine model lifecycle status not known (sample data)"
      : `machine model ${model} lifecycle status is ${label(status)} (sample data)`,
  }];

  const parts = MOCK_KEY_PARTS[model] ?? [];
  const scored = parts.map((p) => ({ p, pts: partPoints(p) }));
  const atRisk = scored.filter((x) => x.pts > 0).sort((a, b) => b.pts - a.pts || a.p.catalog_number.localeCompare(b.p.catalog_number));
  const keyPts = Math.min(KEY_PARTS_MAX, scored.reduce((s, x) => s + x.pts, 0));
  factors.push({
    name: "key_parts", points: keyPts,
    reason: parts.length === 0 ? "no key spare parts listed for this machine"
      : atRisk.length === 0 ? `all ${parts.length} key spare part(s) available and on the shelf`
      : atRisk.map((x) => `${x.p.catalog_number} (${label(x.p.status)}, ${x.p.qty} on shelf)`).join("; "),
  });

  const cost = m.downtime_cost_per_hour;
  if (cost != null) {
    const pts = cost >= 50000 ? 10 : cost >= 10000 ? 5 : 0;
    factors.push({ name: "downtime_cost", points: pts, reason: `downtime costs ${cost} per hour` });
  }
  const hist = MOCK_FAILURES[model];
  if (hist) {
    const freq = hist.failures >= 6 ? 15 : hist.failures >= 3 ? 10 : hist.failures >= 1 ? 5 : 0;
    const down = hist.minutes >= 1440 ? 10 : hist.minutes >= 480 ? 5 : 0;
    factors.push({ name: "failure_frequency", points: freq, reason: `${hist.failures} failure work order(s) in the last 24 months (sample data)` });
    factors.push({ name: "failure_downtime", points: down, reason: `${hist.minutes / 60} h of failure downtime in the last 24 months (sample data)` });
  }
  const crit = m.criticality ?? 3;
  const mult = CRITICALITY[crit] ?? 1;
  const subtotal = factors.reduce((s, f) => s + f.points, 0);
  const adjusted = Math.round(subtotal * mult);
  factors.push({ name: "criticality", points: adjusted - subtotal, reason: `machine criticality ${crit}/5 multiplies ${subtotal} by ${mult}` });
  if (adjusted > 100) factors.push({ name: "cap", points: 100 - adjusted, reason: "score capped at 100" });
  const score = Math.min(100, adjusted);

  return {
    device_name: m.name, catalog_number: model, score, band: bandFor(score) as RiskBand, factors,
    weights_version: MOCK_WEIGHTS_VERSION, category: m.category ?? "other", oem: m.oem ?? null, model: model || null,
    catalog_part_id: null, lifecycle_status: status, lifecycle_source_url: null,
    key_parts: parts.map((p, i) => ({
      catalog_part_id: `mock-part-${model}-${i}`, manufacturer: m.oem ?? null, catalog_number: p.catalog_number,
      series: null, description: p.description, lifecycle_status: p.status, lifecycle_source_url: null, qty_on_shelf: p.qty,
    })),
    failures: hist?.failures ?? 0, failure_downtime_minutes: hist?.minutes ?? 0,
  };
}
