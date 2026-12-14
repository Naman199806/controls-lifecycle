/** Mock compliance data for mock mode (no API configured). Synthetic, not customer data.
 *  Ids match the plants mock (line-a1 "Filler line 1", machines mach-filler / mach-press / mach-robot). */
import type {
  AuditEntry, AuditPage, ComplianceSettings, EnergySource, IncidentLoto, LineEvidence, LotoRecord, LotoTemplate,
} from "./types";

const ANA = "0190f3c2-0000-7000-8000-00000000a0a1";
const RAJ = "0190f3c2-0000-7000-8000-00000000b0b2";
const MEI = "0190f3c2-0000-7000-8000-00000000c0c3";
export const MOCK_PEOPLE: Record<string, string> = { [ANA]: "Ana Silva (maintenance)", [RAJ]: "Raj Patel (controls)", [MEI]: "Mei Chen (quality)" };

const t = (minsAgo: number) => new Date(Date.parse("2026-12-08T09:30:00Z") - minsAgo * 60_000).toISOString();

const FILLER_SOURCES: EnergySource[] = [
  { kind: "electrical", label: "Main disconnect", isolation_point: "Q1, panel +A1 door", method: "Open Q1, lock, try start from the HMI" },
  { kind: "pneumatic", label: "Plant air", isolation_point: "V1 lockable dump valve, infeed side", method: "Close V1, bleed, gauge reads 0 bar" },
  { kind: "gravity", label: "Star wheel guard", isolation_point: "Guard hinge pin P2", method: "Raise guard, insert pin P2" },
  { kind: "stored_electrical", label: "Servo DC bus", isolation_point: "Drive rack +A2", method: "Wait 5 min, check DC bus LED off" },
];

export const MOCK_TEMPLATES: Record<string, LotoTemplate> = {
  "mach-filler": { machine_id: "mach-filler", exists: true, energy_sources: FILLER_SOURCES,
    note: "All four before reaching into the infeed or star wheel.", updated_by: RAJ, updated_at: t(60 * 24 * 12) },
  "mach-press": { machine_id: "mach-press", exists: true, energy_sources: [
    { kind: "electrical", label: "Press main switch", isolation_point: "Q3, panel +B1", method: "Lock off, try start" },
    { kind: "hydraulic", label: "Ram accumulator", isolation_point: "Valve HV-2", method: "Open bleed, gauge 0 bar" },
    { kind: "gravity", label: "Upper die", isolation_point: "Safety blocks", method: "Insert die blocks" },
  ], note: null, updated_by: RAJ, updated_at: t(60 * 24 * 30) },
};

const rec = (over: Partial<LotoRecord> & Pick<LotoRecord, "id" | "machine_id" | "status" | "reason">): LotoRecord => ({
  line_id: "line-a1", incident_id: null, energy_sources: FILLER_SOURCES, locks: [{ person: "Ana Silva", lock_no: "L-07" }],
  locked_by: ANA, locked_at: t(42), verified_by: null, verified_at: null, verification_note: null,
  released_by: null, released_at: null, release_note: null, controls_equipment: false, ...over,
});

export const MOCK_LOTO: { items: LotoRecord[]; next_cursor: null } = {
  items: [
    rec({ id: "0190f3c2-7d10-7a3b-9c11-00000000l0c1", machine_id: "mach-filler", status: "locked",
      reason: "Clear infeed jam at the star wheel", incident_id: "0190f3c2-7d10-7a3b-9c11-4e2a5d6b7c80",
      locks: [{ person: "Ana Silva", lock_no: "L-07" }, { person: "Tom Weber", lock_no: "L-12" }], locked_at: t(18) }),
    rec({ id: "0190f3c2-7d10-7a3b-9c11-00000000l0c2", machine_id: "mach-press", status: "verified", reason: "Die change, tool 44",
      energy_sources: MOCK_TEMPLATES["mach-press"].energy_sources, locks: [{ person: "Raj Patel", lock_no: "L-03" }],
      locked_by: RAJ, locked_at: t(95), verified_by: RAJ, verified_at: t(88),
      verification_note: "Try-start from the panel: no motion. HV-2 gauge 0 bar. Die blocks in." }),
    rec({ id: "0190f3c2-7d10-7a3b-9c11-00000000l0c3", machine_id: "mach-filler", status: "released",
      reason: "Replace photo-eye B12", locked_at: t(60 * 26), verified_by: ANA, verified_at: t(60 * 26 - 6),
      verification_note: "Try-start: no motion; 0 bar; DC bus LED off", released_by: ANA, released_at: t(60 * 25),
      release_note: "Guards back, area clear, operator informed" }),
  ],
  next_cursor: null,
};

const e = (id: number, minsAgo: number, over: Partial<AuditEntry>): AuditEntry => ({
  id, at: t(minsAgo), user_id: ANA, action: "", source: "db", line_id: "line-a1", machine_id: "mach-filler",
  target_table: null, target_id: null, method: null, route: null, status_code: null, request_id: null, detail: {}, ...over,
});

export const MOCK_AUDIT: AuditPage = {
  items: [
    // Brief 206: permission, link and ticket-routing changes, with device, IP and before/after (sample).
    e(1015, 4, { source: "app", action: "permissions.changed", line_id: null, machine_id: null, target_table: "permission_override",
      detail: { device: "desktop", ip: "203.0.113.9", before: { denied: 0 }, after: { denied: 1, rules: ["tickets.close:maintenance"] } } }),
    e(1014, 9, { source: "app", action: "link.revoked", line_id: null, machine_id: null, target_table: "access_link", target_id: "l-guest",
      detail: { device: "phone", ip: "198.51.100.4", before: { status: "active" }, after: { status: "revoked", kind: "guest" } } }),
    e(1013, 12, { source: "api", action: "POST /tickets/{ticket_id}/route", method: "POST", route: "/tickets/{ticket_id}/route", status_code: 200,
      line_id: null, machine_id: null, detail: { device: "phone", ip: "198.51.100.8" } }),
    e(1012, 17, { action: "loto_record.created", target_table: "loto_record", target_id: "0190f3c2-…-l0c1", detail: { op: "insert", status: "locked" } }),
    e(1011, 17, { source: "api", action: "POST /machines/{machine_id}/loto", method: "POST", route: "/machines/{machine_id}/loto",
      status_code: 201, request_id: "0190f3c2-9a0e-7c11-b2d4-5e6f7a8b9c0d", target_table: "machines", target_id: "mach-filler", detail: { principal: "user" } }),
    e(1010, 21, { action: "incident_event.created", target_table: "incident_event", detail: { op: "insert", kind: "action" } }),
    e(1009, 64, { user_id: MEI, action: "problem_report.approved", machine_id: "mach-press", target_table: "problem_report",
      target_id: "0190e1aa-…-8d01", detail: { op: "update", from_status: "in_review", status: "approved", kind: "8d", version: 3 } }),
    e(1008, 88, { user_id: RAJ, action: "loto_record.verified", machine_id: "mach-press", target_table: "loto_record", detail: { op: "update", from_status: "locked", status: "verified" } }),
    e(1007, 140, { user_id: RAJ, source: "api", action: "PUT /settings/compliance", method: "PUT", route: "/settings/compliance",
      status_code: 200, request_id: "0190f3c1-11aa-7c11-b2d4-000000000007", line_id: null, machine_id: null }),
    e(1006, 141, { user_id: RAJ, action: "compliance_setting.updated", line_id: null, machine_id: null, target_table: "compliance_setting",
      detail: { op: "update", audit_retention_days: 3650 } }),
    e(1005, 60 * 5, { user_id: RAJ, action: "api_key.revoked", line_id: null, machine_id: null, target_table: "api_key", target_id: "ck_8f2a1", detail: { op: "update" } }),
    e(1004, 60 * 6, { user_id: RAJ, action: "extraction.confirmed", machine_id: "mach-robot", target_table: "extraction", detail: { op: "update", status: "confirmed" } }),
    e(1003, 60 * 7, { user_id: RAJ, source: "api", action: "POST /tenant/export", method: "POST", route: "/tenant/export",
      status_code: 200, request_id: "0190f3c0-77aa-7c11-b2d4-000000000003", line_id: null, machine_id: null }),
  ],
  next_cursor: null,
};

export const MOCK_SETTINGS: ComplianceSettings = {
  audit_retention_days: 2555, loto_retention_days: 2555, min_retention_days: 365, updated_by: RAJ, updated_at: t(141),
};

const IATF = "IATF 16949:2016", ISO = "ISO 9001:2015";
const C = {
  pr: [{ standard: ISO, clause: "10.2", title: "Nonconformity and corrective action" }, { standard: IATF, clause: "10.2.3", title: "Problem solving" }, { standard: IATF, clause: "10.2.4", title: "Error-proofing" }],
  sop: [{ standard: ISO, clause: "7.5.2", title: "Creating and updating documented information" }, { standard: ISO, clause: "7.5.3", title: "Control of documented information" }, { standard: ISO, clause: "8.5.1", title: "Control of production and service provision" }, { standard: IATF, clause: "8.5.1.2", title: "Standardised work - operator instructions and visual standards" }],
  pfmea: [{ standard: ISO, clause: "6.1", title: "Actions to address risks and opportunities" }, { standard: IATF, clause: "6.1.2.1", title: "Risk analysis" }, { standard: IATF, clause: "8.3.5.2", title: "Manufacturing process design output" }],
  tr: [{ standard: ISO, clause: "7.2", title: "Competence" }, { standard: IATF, clause: "7.2.1", title: "Competence - supplemental" }, { standard: IATF, clause: "7.2.2", title: "Competence - on-the-job training" }],
};

export const MOCK_EVIDENCE: LineEvidence = {
  line_id: "line-a1",
  items: [
    { kind: "problem_report", id: "0190e1aa-0000-7000-8000-0000000008d1", title: "Cap press: short stroke, 8D", status: "approved", version: 3, approved: true, approved_at: t(64), machine_id: "mach-press", clauses: C.pr },
    { kind: "problem_report", id: "0190e1aa-0000-7000-8000-0000000003d2", title: "Filler infeed jam, 3D", status: "in_review", version: 1, approved: false, approved_at: null, machine_id: "mach-filler", clauses: C.pr },
    { kind: "sop", id: "0190e1aa-0000-7000-8000-00000000s0p1", title: "Clear a star wheel jam safely", status: "approved", version: 2, approved: true, approved_at: t(60 * 24 * 3), machine_id: "mach-filler", clauses: C.sop },
    { kind: "pfmea", id: "0190e1aa-0000-7000-8000-00000000f0e1", title: "PFMEA 101", status: "approved", version: 4, approved: true, approved_at: t(60 * 24 * 9), machine_id: "mach-filler", clauses: C.pfmea },
  ],
  coverage: [
    ...[...C.pfmea.slice(1), ...C.tr.slice(1), ...C.sop.slice(3), ...C.pr.slice(1)].map((c) => ({ ...c, records: c.clause.startsWith("7.2") ? 0 : 1 })),
    ...[C.pfmea[0], C.tr[0], ...C.sop.slice(0, 3), C.pr[0]].map((c) => ({ ...c, records: c.clause === "7.2" ? 0 : 1 })),
  ].sort((a, b) => a.standard.localeCompare(b.standard) || a.clause.localeCompare(b.clause, undefined, { numeric: true })),
  sources: [
    { kind: "problem_report", state: "ok" }, { kind: "sop", state: "ok" }, { kind: "pfmea", state: "ok" },
    { kind: "training", state: "not_installed" },
  ],
};

export function mockIncidentLoto(incidentId: string): IncidentLoto {
  return {
    incident_id: incidentId, machine_id: "mach-filler",
    prompt: {
      needed: true, open_records: 0, rule: "loto.hands_on.v1",
      source: "OSHA 29 CFR 1910.147 (control of hazardous energy): servicing and maintenance where unexpected energization or release of stored energy could cause injury",
      hands_on: [{ source: "event:action", text: "Cleared the jam at the star wheel", matched: "cleared the jam" }],
    },
    records: [],
  };
}
