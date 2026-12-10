/** PM audit services (brief 156). Every flag comes from rules.pm_audit on the API; the web only shows it.
 *  Offline (no API configured) they serve the generated demo line (./demo-data). */
import { api, API_CONFIGURED } from "@/lib/api";
import { DEMO_PM_AUDIT, DEMO_PM_AUDIT_SUMMARY } from "./demo-data";
import type { PmAudit, PmAuditSummary } from "./types";

const enc = encodeURIComponent;
const pause = (ms: number) => new Promise((r) => setTimeout(r, ms));
const DEMO_LINE = DEMO_PM_AUDIT.line_id;

export async function getPmAudit(lineId: string, windowDays = 365): Promise<PmAudit> {
  if (!API_CONFIGURED) {
    await pause(150);
    if (lineId === DEMO_LINE) return DEMO_PM_AUDIT;
    return { ...DEMO_PM_AUDIT, line_id: lineId, audit: { ...DEMO_PM_AUDIT.audit, machines: [], counts: {} }, manual_notes: [] };
  }
  return api.get<PmAudit>(`/lines/${enc(lineId)}/pm/audit`, { query: { window_days: windowDays }, timeoutMs: 60_000 });
}

export async function summarisePmAudit(lineId: string, windowDays = 365): Promise<PmAuditSummary> {
  if (!API_CONFIGURED) {
    await pause(400);
    return lineId === DEMO_LINE ? DEMO_PM_AUDIT_SUMMARY
      : { ai_status: "no_flags", cites: [], label: DEMO_PM_AUDIT_SUMMARY.label, message: "No flags to summarise." };
  }
  return api.post<PmAuditSummary>(`/lines/${enc(lineId)}/pm/audit/summary`, { body: { window_days: windowDays }, timeoutMs: 120_000 });
}
