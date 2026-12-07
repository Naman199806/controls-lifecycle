/**
 * Offline RiskReport for mock mode (no API): same shape as the API's `format=json`, built from the
 * mock plant db, the demo lifecycle table and the mock risk scorer. Every value is labelled demo data.
 * Replacement candidates only ever carry a (demo) rule verdict, never a bare "compatible".
 */
import { lifecycleOf, STATUS_RANK } from "../risk/lifecycle";
import { mockRisk, MOCK_WEIGHTS_VERSION } from "../risk/mock-risk";
import type { Machine, Match, StoredDevice } from "../../lib/types";
import type { ReportCandidate, ReportDevice, ReportScope, RiskReport } from "./types";

export interface MockMachineInput {
  machine: Machine;
  lineName: string;
  devices: StoredDevice[];
  /** Storeroom matches; null when no storeroom was checked. */
  matches: Match[] | null;
}

export interface MockReportInput {
  company: string;
  scope: ReportScope;
  scopeName: string;
  plantName: string;
  /** yyyy-mm-dd */
  today: string;
  machines: MockMachineInput[];
}

const DEMO_SOURCE = "Demo lifecycle data";
const DEMO_CHECKED = "2026-01-15";
const SUCCESSORS: Record<string, string> = { "1756-ENBT": "1756-EN2T", "1756-L61": "1756-L81E" };
const LABELS: Record<string, string> = {
  active: "Active", active_mature: "Active Mature", end_of_life: "End of Life", discontinued: "Discontinued", unknown: "Unknown",
};

function candidatesFor(catalog: string): ReportCandidate[] {
  const next = SUCCESSORS[catalog];
  if (!next) return [];
  return [{
    catalog_number: next,
    verdict: "needs_review",
    verdict_label: "Rule verdict: Needs review",
    reasons: [`${next} is listed as the successor of ${catalog}; a successor is not proof of drop-in replacement.`],
    citations: [{
      rule_id: "MOCK-SUCC-001", source_url: "https://example.com/rules/MOCK-SUCC-001",
      source_note: "Demo rule: a documented successor still needs an engineering review.", synthetic: true,
    }],
  }];
}

function spares(m: Match | undefined, checked: boolean): { onShelf: number | null; note: string } {
  if (!checked) return { onShelf: null, note: "No storeroom checked" };
  if (!m || m.match_type === "no_spare") return { onShelf: 0, note: "No spare in stock" };
  if (m.match_type === "exact") {
    return m.qty_available > 0 ? { onShelf: m.qty_available, note: `${m.qty_available} exact spare(s)` } : { onShelf: 0, note: "Listed, none usable" };
  }
  return { onShelf: 0, note: `${m.mismatch_qty ?? 0} in other series (${(m.mismatch_series ?? []).join(", ") || "?"}); check compatibility` };
}

export function buildMockReport(input: MockReportInput): RiskReport {
  const rows: ReportDevice[] = [];
  for (const mi of input.machines) {
    if (mi.devices.length === 0) continue;
    const byName = new Map((mi.matches ?? []).map((m) => [m.device_name, m]));
    const risk = mockRisk({
      items: mi.devices.map((d) => {
        const status = lifecycleOf(d.device.catalog_number, true).status;
        const m = byName.get(d.device.name);
        return {
          device: d.device,
          criticality: mi.machine.criticality ?? 3,
          ...(mi.machine.downtime_cost_per_hour != null ? { downtime_cost_per_hour: mi.machine.downtime_cost_per_hour } : {}),
          ...(status !== "unknown" ? { lifecycle_status: status } : {}),
          ...(m ? { match: { match_type: m.match_type, qty_available: m.qty_available } } : mi.matches ? { match: { match_type: "no_spare" as const, qty_available: 0 } } : {}),
        };
      }),
    });
    mi.devices.forEach((d, i) => {
      const dv = d.device;
      const lc = lifecycleOf(dv.catalog_number, true);
      const known = lc.status !== "unknown";
      const sp = spares(byName.get(dv.name), mi.matches != null);
      const score = risk.scores[i];
      rows.push({
        device_name: dv.name,
        catalog_number: dv.series && !dv.catalog_number.includes("/") ? `${dv.catalog_number}/${dv.series}` : dv.catalog_number,
        description: lc.description,
        vendor: dv.vendor,
        machine: mi.machine.name,
        line: mi.lineName,
        slot: dv.slot ?? null,
        lifecycle: {
          status: lc.status, label: LABELS[lc.status], description: lc.description,
          source_url: null, source_label: known ? DEMO_SOURCE : "Not checked yet", checked_on: known ? DEMO_CHECKED : null,
        },
        spares_on_shelf: sp.onShelf,
        spare_note: sp.note,
        risk_score: score.score,
        risk_band: score.band,
        factors: score.factors,
        candidates: candidatesFor(dv.catalog_number),
      });
    });
  }
  rows.sort((a, b) => b.risk_score - a.risk_score
    || STATUS_RANK[b.lifecycle.status] - STATUS_RANK[a.lifecycle.status]
    || a.machine.localeCompare(b.machine) || a.device_name.localeCompare(b.device_name));
  const spares_checked = input.machines.length > 0 && input.machines.every((m) => m.matches != null);
  const top = rows[0];
  const cites = new Map(rows.flatMap((r) => r.candidates.flatMap((c) => c.citations)).map((c) => [c.rule_id, c]));
  return {
    demo: true,
    cover: {
      company: input.company, scope: input.scope, scope_name: input.scopeName, plant_name: input.plantName,
      report_date: input.today, title: "Lifecycle risk report", generated_by: "Racklore",
    },
    summary: {
      devices: rows.length,
      end_of_life: rows.filter((r) => r.lifecycle.status === "end_of_life").length,
      discontinued: rows.filter((r) => r.lifecycle.status === "discontinued").length,
      no_spare: rows.filter((r) => r.spares_on_shelf === 0).length,
      top_risk_score: top?.risk_score ?? 0,
      top_risk_band: top?.risk_band ?? "low",
      spares_checked,
      machines: input.machines.length,
    },
    devices: rows,
    method: {
      weights_version: MOCK_WEIGHTS_VERSION,
      bands: { low: 0, medium: 25, high: 50, critical: 75 },
      paragraphs: [
        "Demo data: this report was built offline from demo lifecycle data and demo weights. Connect the API for real scores.",
        "Each device gets a risk score from 0 to 100. The score is a planning signal for spares and lifecycle exposure. It does not say whether a part is compatible or safe to install.",
        "Lifecycle status, spare coverage, firmware age and downtime cost add points; machine criticality adds more. Scores are capped at 100.",
        "Replacement candidates are documented successors. Each one shows only the rules engine verdict and the rule it cites; anything a rule does not cover reads Needs review.",
      ],
    },
    sources: [
      ...[...cites.values()].map((c) => ({ kind: "rule" as const, reference: c.rule_id, url: c.source_url, note: c.source_note, checked_on: null })),
      { kind: "weights" as const, reference: MOCK_WEIGHTS_VERSION, url: null, note: "Demo weights (offline mode)", checked_on: null },
    ],
  };
}
