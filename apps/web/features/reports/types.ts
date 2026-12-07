/**
 * The RiskReport JSON from `GET /{plants|machines}/{id}/report?format=json` (services/api/src/api/reports/model.py).
 *
 * Hand-mirrored for now: the report router is registered in api/main.py at merge time, and these
 * should then become `components["schemas"][...]` aliases in lib/types.ts once contracts/openapi.json
 * carries them (see the PR's integration notes).
 */
import type { LifecycleStatus } from "../../components/ui/lifecycle";

export type ReportScope = "plant" | "machine";
export type ReportFormat = "xlsx" | "pdf";
export type ReportVerdict = "compatible" | "not_compatible" | "needs_review";

export interface ReportCitation { rule_id: string; source_url: string; source_note: string; synthetic: boolean }
export interface ReportCandidate {
  catalog_number: string;
  verdict: ReportVerdict;
  verdict_label: string;
  reasons: string[];
  citations: ReportCitation[];
}
export interface ReportLifecycle {
  status: LifecycleStatus;
  label: string;
  source_url: string | null;
  source_label: string;
  checked_on: string | null;
  description: string | null;
}
export interface ReportFactor { name: string; points: number; reason: string }
export interface ReportDevice {
  device_name: string;
  catalog_number: string;
  description: string | null;
  vendor: string;
  machine: string;
  line: string;
  slot: number | null;
  lifecycle: ReportLifecycle;
  spares_on_shelf: number | null;
  spare_note: string;
  risk_score: number;
  risk_band: string;
  factors: ReportFactor[];
  candidates: ReportCandidate[];
}
export interface RiskReport {
  cover: {
    company: string; scope: ReportScope; scope_name: string; plant_name: string;
    report_date: string; title: string; generated_by: string;
  };
  summary: {
    devices: number; end_of_life: number; discontinued: number; no_spare: number;
    top_risk_score: number; top_risk_band: string; spares_checked: boolean; machines: number;
  };
  devices: ReportDevice[];
  method: { weights_version: string; bands: Record<string, number>; paragraphs: string[] };
  sources: { kind: "lifecycle" | "rule" | "weights"; reference: string; url: string | null; note: string; checked_on: string | null }[];
  /** Set by the offline builder only: the data on screen is demo data. */
  demo?: boolean;
}
