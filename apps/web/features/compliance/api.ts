/** Compliance API calls (audit trail, retention, evidence, export, LOTO). Offline (no API configured) they run on
 *  synthetic mock data; downloads then explain that files come from the API. */
import { API_CONFIGURED, ApiError, api, createClient } from "@/lib/api";
import { auditQuery } from "./logic";
import { MOCK_AUDIT, MOCK_EVIDENCE, MOCK_LOTO, MOCK_SETTINGS, MOCK_TEMPLATES, mockIncidentLoto } from "./mock";
import type {
  AuditFilters, AuditPage, ComplianceSettings, ComplianceSettingsIn, IncidentLoto, LineEvidence, LotoLockIn, LotoPage,
  LotoRecord, LotoStatus, LotoTemplate, LotoTemplateIn,
} from "./types";

const enc = encodeURIComponent;
const pause = (ms: number) => new Promise((r) => setTimeout(r, ms));
let mockRecords: LotoRecord[] | null = null;
const records = () => (mockRecords ??= MOCK_LOTO.items.map((r) => ({ ...r })));

// ---- audit trail -----------------------------------------------------------------------------------

export async function searchAudit(f: AuditFilters, cursor?: string | null, limit = 50): Promise<AuditPage> {
  const { query, error } = auditQuery(f);
  if (error) throw new ApiError("CLIENT_INVALID_INPUT", error, 0, null);
  if (!API_CONFIGURED) {
    await pause(120);
    const q = (query.q ?? "").toLowerCase();
    return { items: MOCK_AUDIT.items.filter((e) =>
      (!query.line_id || e.line_id === query.line_id) && (!query.source || e.source === query.source)
      && (!query.user_id || e.user_id === query.user_id)
      && (!q || e.action.toLowerCase().includes(q) || (e.route ?? "").toLowerCase().includes(q) || e.request_id === query.q)),
    next_cursor: null };
  }
  return api.get<AuditPage>("/audit", { query: { ...query, cursor: cursor ?? undefined, limit } });
}

/** Bytes through the shared client (auth, tenant and request id headers), then a browser download. */
async function download(method: "get" | "post", path: string, query: Record<string, string>, fallback: string): Promise<string> {
  let blob: Blob | null = null;
  let disposition: string | null = null;
  const client = createClient({
    fetch: async (input, init) => {
      const res = await fetch(input, init);
      if (!res.ok) return res;
      blob = await res.blob();
      disposition = res.headers.get("Content-Disposition");
      return new Response("{}", { status: 200, headers: { "Content-Type": "application/json" } });
    },
    timeoutMs: 120_000,
  });
  await client[method](path, { query });
  if (!blob) throw new ApiError("NOT_FOUND", "Nothing to download", 404, null);
  const name = /filename="([^"]+)"/.exec(disposition ?? "")?.[1] ?? fallback;
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 10_000);
  return name;
}

const OFFLINE = () => new ApiError("OFFLINE", "Sample data: exports are built by the API. Connect the app to download.", 0, null);

export async function exportAuditCsv(f: AuditFilters): Promise<string> {
  const { query, error } = auditQuery(f);
  if (error) throw new ApiError("CLIENT_INVALID_INPUT", error, 0, null);
  if (!API_CONFIGURED) { await pause(100); throw OFFLINE(); }
  return download("get", "/audit/export.csv", query, "audit.csv");
}

export async function exportTenant(): Promise<string> {
  if (!API_CONFIGURED) { await pause(100); throw OFFLINE(); }
  return download("post", "/tenant/export", {}, "tenant-export.zip");
}

export async function exportEvidenceZip(lineId: string): Promise<string> {
  if (!API_CONFIGURED) { await pause(100); throw OFFLINE(); }
  return download("get", `/lines/${enc(lineId)}/evidence.zip`, {}, "evidence.zip");
}

// ---- retention -------------------------------------------------------------------------------------

let mockSettings: ComplianceSettings = MOCK_SETTINGS;

export async function getSettings(): Promise<ComplianceSettings> {
  if (!API_CONFIGURED) { await pause(80); return mockSettings; }
  return api.get<ComplianceSettings>("/settings/compliance");
}

export async function putSettings(body: ComplianceSettingsIn): Promise<ComplianceSettings> {
  if (!API_CONFIGURED) {
    await pause(150);
    for (const v of [body.audit_retention_days, body.loto_retention_days]) {
      if (v != null && (v < 365 || v > 36500)) throw new ApiError("STORE_INVALID_INPUT", "Retention must be 365 to 36500 days.", 422, null);
    }
    mockSettings = { ...mockSettings, ...Object.fromEntries(Object.entries(body).filter(([, v]) => v != null)), updated_at: new Date().toISOString() };
    return mockSettings;
  }
  return api.put<ComplianceSettings>("/settings/compliance", { body });
}

// ---- evidence --------------------------------------------------------------------------------------

export async function getEvidence(lineId: string): Promise<LineEvidence> {
  if (!API_CONFIGURED) { await pause(120); return { ...MOCK_EVIDENCE, line_id: lineId }; }
  return api.get<LineEvidence>(`/lines/${enc(lineId)}/evidence`);
}

// ---- LOTO ------------------------------------------------------------------------------------------

export async function listLineLoto(lineId: string, status?: LotoStatus): Promise<LotoPage> {
  if (!API_CONFIGURED) {
    await pause(120);
    return { items: records().filter((r) => r.line_id === lineId || lineId === "line-a1").filter((r) => !status || r.status === status), next_cursor: null };
  }
  return api.get<LotoPage>(`/lines/${enc(lineId)}/loto`, { query: { status, limit: 200 } });
}

export async function getLoto(recordId: string): Promise<LotoRecord> {
  if (!API_CONFIGURED) {
    await pause(80);
    const r = records().find((x) => x.id === recordId);
    if (!r) throw new ApiError("STORE_NOT_FOUND", "LOTO record not found", 404, null);
    return r;
  }
  return api.get<LotoRecord>(`/loto/${enc(recordId)}`);
}

export async function getTemplate(machineId: string): Promise<LotoTemplate> {
  if (!API_CONFIGURED) {
    await pause(80);
    return MOCK_TEMPLATES[machineId] ?? { machine_id: machineId, exists: false, energy_sources: [], note: null, updated_by: null, updated_at: null };
  }
  return api.get<LotoTemplate>(`/machines/${enc(machineId)}/loto/template`);
}

export async function putTemplate(machineId: string, body: LotoTemplateIn): Promise<LotoTemplate> {
  if (!API_CONFIGURED) {
    await pause(150);
    MOCK_TEMPLATES[machineId] = { machine_id: machineId, exists: true, energy_sources: body.energy_sources, note: body.note ?? null, updated_by: null, updated_at: new Date().toISOString() };
    return MOCK_TEMPLATES[machineId];
  }
  return api.put<LotoTemplate>(`/machines/${enc(machineId)}/loto/template`, { body });
}

export async function lockOut(machineId: string, body: LotoLockIn): Promise<LotoRecord> {
  if (!API_CONFIGURED) {
    await pause(150);
    const tpl = MOCK_TEMPLATES[machineId];
    const sources = body.energy_sources ?? tpl?.energy_sources;
    if (!sources?.length) throw new ApiError("STORE_INVALID_INPUT", "This machine has no LOTO template: list its energy sources first", 422, null);
    const r: LotoRecord = {
      id: `mock-${Date.now().toString(16)}`, machine_id: machineId, line_id: "line-a1", incident_id: body.incident_id ?? null,
      reason: body.reason, energy_sources: sources, locks: body.locks, status: "locked", locked_by: null,
      locked_at: new Date().toISOString(), verified_by: null, verified_at: null, verification_note: null,
      released_by: null, released_at: null, release_note: null, controls_equipment: false,
    };
    records().unshift(r);
    return r;
  }
  return api.post<LotoRecord>(`/machines/${enc(machineId)}/loto`, { body });
}

async function step(recordId: string, kind: "verify" | "release", note: string): Promise<LotoRecord> {
  if (!API_CONFIGURED) {
    await pause(150);
    const r = records().find((x) => x.id === recordId);
    if (!r) throw new ApiError("STORE_NOT_FOUND", "LOTO record not found", 404, null);
    const now = new Date().toISOString();
    if (kind === "verify") {
      if (r.status !== "locked") throw new ApiError("STORE_INVALID_TRANSITION", `Cannot verify a ${r.status} record`, 409, null);
      if (!note.trim()) throw new ApiError("STORE_INVALID_INPUT", "Say what was checked to prove zero energy", 422, null);
      Object.assign(r, { status: "verified", verified_at: now, verification_note: note.trim() });
    } else {
      if (r.status === "released") throw new ApiError("STORE_INVALID_TRANSITION", "Already released", 409, null);
      if (r.status === "locked" && !note.trim()) throw new ApiError("STORE_INVALID_INPUT", "Releasing without verification needs a note saying why", 422, null);
      Object.assign(r, { status: "released", released_at: now, release_note: note.trim() || null });
    }
    return { ...r };
  }
  return api.post<LotoRecord>(`/loto/${enc(recordId)}/${kind}`, { body: { note } });
}

export const verifyLoto = (id: string, note: string) => step(id, "verify", note);
export const releaseLoto = (id: string, note: string) => step(id, "release", note);

export async function getIncidentLoto(incidentId: string): Promise<IncidentLoto> {
  if (!API_CONFIGURED) { await pause(80); return mockIncidentLoto(incidentId); }
  return api.get<IncidentLoto>(`/incidents/${enc(incidentId)}/loto`);
}
