/**
 * Offline stand-in for the spares API (mock mode: no NEXT_PUBLIC_INGEST_URL). Synthetic data only.
 * The numbers follow packages/rules/data/spares_policy.yml (spares-1.0.0) so the screen looks like
 * the real rule output. `?mock=empty|error|loading` on /spares shows the other list states.
 */
import { ApiError } from "../../lib/api/client";
import type { SparePlant, SparePriority, SpareRecommendation, SparesRecommendations } from "./types";

export type MockScenario = "data" | "empty" | "error" | "loading";

export function scenarioFrom(value: string | null | undefined): MockScenario {
  return value === "empty" || value === "error" || value === "loading" ? value : "data";
}

export const MOCK_PLANTS: SparePlant[] = [
  { id: "plant-akron", name: "Akron Assembly" },
  { id: "plant-toledo", name: "Toledo (new site)" },
];

const V = "spares-1.0.0";
const AS_OF = "2026-12-07";
const SRC = "https://vendor.example/lifecycle-notices";

interface Seed {
  cat: string; vendor: string; desc: string; installed: number; machines: number; crit: number | null;
  status: string; src?: string; ltb?: string; ltbDays?: number; failures?: number; shelf: number;
  mismatch?: [string, number]; base: number; critAdd: number; lcAdd: number; failAdd?: number;
  target: number; points: number; priority: SparePriority; action: string; migration?: string;
}

function rec(s: Seed): SpareRecommendation {
  const [base, series] = s.cat.includes("/") && /\/[A-Z]$/.test(s.cat) ? s.cat.split("/") : [s.cat, null];
  const label = s.status.replace(/_/g, " ");
  const reasons = [
    `${s.installed} installed on ${s.machines} machine${s.machines === 1 ? "" : "s"} across the plant: base target ${s.base} (source: installed base; policy ${V} base_target)`,
    s.crit == null
      ? `machine criticality not set, treated as 3/5: +${s.critAdd} (source: machine records; policy ${V} criticality_add)`
      : `highest machine criticality ${s.crit}/5: +${s.critAdd} (source: machine records; policy ${V} criticality_add)`,
    s.status === "unknown"
      ? `lifecycle status not known: +0 (source: no confirmed lifecycle record; policy ${V} lifecycle_add)`
      : `lifecycle status is ${label}: +${s.lcAdd} (source: ${s.src}; policy ${V} lifecycle_add)`,
  ];
  if (s.failures) {
    const rows = Array.from({ length: s.failures }, (_, i) => `cmms-2026.csv row ${14 + i * 9} (WO-${48210 + i * 37})`);
    reasons.push(`${s.failures} failure work order${s.failures === 1 ? "" : "s"} in the last 24 months: +${s.failAdd} (source: ${rows.join("; ")}; policy ${V} failure_add)`);
  }
  if (s.shelf) reasons.push(`${s.shelf} exact spare(s) on the shelf (source: storeroom import, exact match on catalog number and series)`);
  else if (s.mismatch) reasons.push(`${s.mismatch[1]} on the shelf only in series ${s.mismatch[0]}; counted as zero, a different series is not a spare until a rule verdict says so (source: storeroom import, exact match rule)`);
  else reasons.push("no exact spare on the shelf (source: storeroom import)");
  if (s.ltb) reasons.push(`last-time-buy date ${s.ltb} is in ${s.ltbDays} days (source: ${s.src})`);
  return {
    catalog_number: s.cat, base_catalog_number: base, series, vendor: s.vendor, description: s.desc,
    installed_qty: s.installed, machines: s.machines, max_criticality: s.crit, lifecycle_status: s.status,
    lifecycle_source_url: s.src ?? null, last_time_buy: s.ltb ?? null, failures: s.failures ?? 0,
    on_shelf: s.shelf, mismatch_on_shelf: s.mismatch?.[1] ?? 0, target_qty: s.target,
    shortfall: Math.max(0, s.target - s.shelf), priority: s.priority, priority_points: s.points,
    action: s.action, reasons, migration_device_id: s.migration ?? null,
  };
}

const RA = "Rockwell Automation";

export function seedRecommendations(plant: SparePlant = MOCK_PLANTS[0]): SparesRecommendations {
  const items = [
    rec({ cat: "1756-IB16/A", vendor: RA, desc: "ControlLogix 16-point 24 V DC input", installed: 28, machines: 6, crit: 5,
      status: "end_of_life", src: `${SRC}/1756-IB16`, ltb: "2027-06-30", ltbDays: 205, failures: 2, shelf: 1,
      base: 3, critAdd: 1, lcAdd: 1, failAdd: 1, target: 6, points: 93, priority: "critical",
      action: "Buy 5 before the last-time-buy date 2027-06-30" }),
    rec({ cat: "1756-L61/B", vendor: RA, desc: "ControlLogix 5561 controller, 2 MB", installed: 3, machines: 3, crit: 5,
      status: "discontinued", src: `${SRC}/1756-L61`, shelf: 0, mismatch: ["A", 2], base: 1, critAdd: 1, lcAdd: 2,
      target: 4, points: 80, priority: "critical", action: "Buy remaining stock or plan migration", migration: "dev-plc-filler-2" }),
    rec({ cat: "22F-D013N104", vendor: RA, desc: "PowerFlex 4M drive, 5.5 kW, 480 V", installed: 6, machines: 4, crit: 4,
      status: "active_mature", src: `${SRC}/22F`, failures: 3, shelf: 0, base: 1, critAdd: 1, lcAdd: 0, failAdd: 2,
      target: 4, points: 60, priority: "high", action: "Buy 4" }),
    rec({ cat: "1756-EN2T/D", vendor: RA, desc: "ControlLogix EtherNet/IP bridge", installed: 14, machines: 5, crit: 5,
      status: "active", src: `${SRC}/1756-EN2T`, shelf: 1, base: 2, critAdd: 1, lcAdd: 0,
      target: 3, points: 40, priority: "medium", action: "Buy 2" }),
    rec({ cat: "6ES7315-2EH14-0AB0", vendor: "Siemens", desc: "SIMATIC S7-300 CPU 315-2 PN/DP", installed: 2, machines: 2, crit: 3,
      status: "end_of_life", src: "https://vendor.example/siemens/6ES7315", shelf: 1, base: 1, critAdd: 0, lcAdd: 1,
      target: 2, points: 40, priority: "medium", action: "Buy 1" }),
    rec({ cat: "FX3U-32MR/ES", vendor: "Mitsubishi Electric", desc: "MELSEC FX3U base unit, 32 I/O", installed: 4, machines: 1, crit: 2,
      status: "unknown", shelf: 0, base: 1, critAdd: 0, lcAdd: 0, target: 1, points: 30, priority: "medium", action: "Buy 1" }),
    rec({ cat: "1734-IB8/C", vendor: RA, desc: "POINT I/O 8-point 24 V DC input", installed: 9, machines: 2, crit: 1,
      status: "active", src: `${SRC}/1734-IB8`, shelf: 0, base: 1, critAdd: 0, lcAdd: 0, target: 1, points: 20,
      priority: "low", action: "Buy 1" }),
    rec({ cat: "1769-L33ER/A", vendor: RA, desc: "CompactLogix 5370 controller", installed: 2, machines: 2, crit: 3,
      status: "active", src: `${SRC}/1769-L33ER`, shelf: 2, base: 1, critAdd: 0, lcAdd: 0, target: 1, points: 0,
      priority: "covered", action: "Covered" }),
    rec({ cat: "2711P-T10C21D8S", vendor: RA, desc: "PanelView Plus 7, 10.4 in", installed: 5, machines: 5, crit: 4,
      status: "active_mature", src: `${SRC}/2711P`, shelf: 2, base: 1, critAdd: 1, lcAdd: 0, target: 2, points: 0,
      priority: "covered", action: "Covered" }),
  ];
  return build(plant, items);
}

function build(plant: SparePlant, items: SpareRecommendation[]): SparesRecommendations {
  const by: Record<SparePriority, number> = { critical: 0, high: 0, medium: 0, low: 0, covered: 0 };
  for (const r of items) by[r.priority] += 1;
  return {
    plant_id: plant.id, plant_name: plant.name, items, policy_version: V, as_of: AS_OF, next_cursor: null,
    note: "Quantities only. A rule verdict on the migration plan decides any replacement; a different series on the shelf is not counted as a spare.",
    totals: {
      lines: items.length, installed: items.reduce((n, r) => n + r.installed_qty, 0),
      on_shelf: items.reduce((n, r) => n + r.on_shelf, 0), target: items.reduce((n, r) => n + r.target_qty, 0),
      shortfall: items.reduce((n, r) => n + r.shortfall, 0), by_priority: by,
    },
  };
}

export const mockOps = {
  plants: (): SparePlant[] => MOCK_PLANTS.map((p) => ({ ...p })),
  recommendations(plantId: string, scenario: MockScenario): SparesRecommendations {
    if (scenario === "error") {
      throw new ApiError("SERVICE_UNAVAILABLE", "The spares service is not reachable. Try again in a minute.", 503, "req-mock-spares-503");
    }
    const plant = MOCK_PLANTS.find((p) => p.id === plantId);
    if (!plant) throw new ApiError("STORE_NOT_FOUND", "Plant not found", 404, "req-mock-spares-404");
    if (scenario === "empty" || plant.id !== "plant-akron") return build(plant, []);
    return seedRecommendations(plant);
  },
};
