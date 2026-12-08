/** Compliance types, from the generated OpenAPI schema (services/api/src/api/routes/audit.py and loto.py). */
import type { components } from "@/lib/api/schema";

type S = components["schemas"];
export type AuditEntry = S["AuditEntryOut"];
export type AuditPage = S["AuditPage"];
export type ComplianceSettings = S["ComplianceSettingsOut"];
export type ComplianceSettingsIn = S["ComplianceSettingsIn"];
export type LineEvidence = S["LineEvidenceOut"];
export type EvidenceItem = S["EvidenceItemOut"];
export type ClauseCoverage = S["ClauseCoverage"];
export type EnergySource = S["LotoEnergySource"];
export type LotoLock = S["LotoLock"];
export type LotoTemplate = S["LotoTemplateOut"];
export type LotoTemplateIn = S["LotoTemplateIn"];
export type LotoLockIn = S["LotoLockIn"];
export type LotoRecord = S["LotoRecordOut"];
export type LotoPage = S["LotoPage"];
export type IncidentLoto = S["IncidentLotoOut"];
export type EnergyKind = EnergySource["kind"];
export type LotoStatus = LotoRecord["status"];

/** Audit search filters as the page holds them (dates are YYYY-MM-DD). */
export interface AuditFilters {
  user_id?: string;
  line_id?: string;
  machine_id?: string;
  action?: string;
  source?: "api" | "db" | "app";
  since?: string;
  until?: string;
  q?: string;
}
