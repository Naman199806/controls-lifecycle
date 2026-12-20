/** Security settings API calls (brief 111). Offline (no API configured) they run on synthetic mock data, so the
 *  page can be designed and screenshotted; downloads then explain that files come from the API. */
import { API_CONFIGURED, ApiError, api } from "@/lib/api";
import { exportAuditCsv } from "@/features/compliance/api";
import { PUBLIC_MAIL_DOMAINS, normalizeDomain } from "./logic";
import type { RetentionIn, RetentionSettings, DeletionIn, DeletionList, DeletionRequest, ExportList, SsoSettings, SsoSettingsIn, TenantExport } from "./types";

const enc = encodeURIComponent;
const pause = (ms: number) => new Promise((r) => setTimeout(r, ms));
const PROVIDERS: SsoSettings["providers"] = [
  { id: "azure", name: "Microsoft Entra ID" }, { id: "google", name: "Google Workspace" },
];
const OWNER = "00000000-0000-4000-8000-00000000a001";
const MOCK_NAME = "Acme Foods (sample)";

const hoursAgo = (h: number) => new Date(Date.now() - h * 3_600_000).toISOString();
const hoursAhead = (h: number) => new Date(Date.now() + h * 3_600_000).toISOString();

let sso: SsoSettings;
let exports_: TenantExport[];
let seeded = false;
/** Sample state, built on first use (never at import: no clock during prerender). */
function seed() {
  if (seeded) return;
  seeded = true;
  sso = {
    configured: true, provider: "azure", provider_name: "Microsoft Entra ID", domain: "acme-foods.example.com",
    enforced: false, updated_by: OWNER, updated_at: hoursAgo(50), providers: PROVIDERS, session_sso: true,
    session_email: "pat.owner@acme-foods.example.com",
  };
  exports_ = [
    { id: "018f0000-0000-7000-8000-00000000e002", status: "ready", requested_by: OWNER, requested_at: hoursAgo(2),
      ready_at: hoursAgo(2), expires_at: hoursAhead(22), expired: false, size_bytes: 48_211_456, table_count: 96,
      file_count: 214, error: null, downloads: 1, download_url: "/tenant/exports/018f0000-0000-7000-8000-00000000e002/download?t=sample" },
    { id: "018f0000-0000-7000-8000-00000000e001", status: "ready", requested_by: OWNER, requested_at: hoursAgo(26 * 24),
      ready_at: hoursAgo(26 * 24), expires_at: hoursAgo(25 * 24), expired: true, size_bytes: 41_903_104, table_count: 94,
      file_count: 198, error: null, downloads: 2, download_url: null },
  ];
}
let deletions: DeletionRequest[] = [];

const offline = () => new ApiError("OFFLINE", "Sample data: exports are built by the API. Connect the app to download.", 0, null);

// ---- data retention (brief 293) --------------------------------------------------------------------
let retention: RetentionSettings = { raw_days: 30, minute_days: 395, hour_days: null, is_default: true, lines: [] };
const retentionWithLines = (r: RetentionSettings): RetentionSettings => ({
  ...r, lines: [
    { data: "Raw readings", kept: `${r.raw_days} days`, detail: "Every tag value as it was read from the plant, then deleted." },
    { data: "Per-minute values", kept: `${r.minute_days} days`, detail: "Count, average, minimum and maximum for each tag and minute." },
    { data: "Per-hour values", kept: r.hour_days === null ? "kept" : `kept for ${r.hour_days} days`, detail: "The same figures per hour, for long trends." },
  ],
});

export async function getRetention(): Promise<RetentionSettings> {
  if (!API_CONFIGURED) { await pause(100); return retentionWithLines(retention); }
  return api.get<RetentionSettings>("/settings/data-retention");
}

export async function putRetention(body: RetentionIn): Promise<RetentionSettings> {
  if (!API_CONFIGURED) { await pause(120); retention = { ...retention, ...body, is_default: false }; return retentionWithLines(retention); }
  return api.put<RetentionSettings>("/settings/data-retention", { body });
}

// ---- SSO -------------------------------------------------------------------------------------------

export async function getSso(): Promise<SsoSettings> {
  if (!API_CONFIGURED) { seed(); await pause(120); return { ...sso }; }
  return api.get<SsoSettings>("/settings/security/sso");
}

export async function putSso(body: SsoSettingsIn): Promise<SsoSettings> {
  if (!API_CONFIGURED) {
    seed();
    await pause(150);
    const domain = normalizeDomain(body.domain);
    if (PUBLIC_MAIL_DOMAINS.has(domain)) throw new ApiError("STORE_INVALID_INPUT", "a public mail domain cannot be used for single sign-on", 422, null);
    const name = PROVIDERS.find((p) => p.id === body.provider)?.name ?? body.provider;
    sso = { ...sso, configured: true, provider: body.provider, provider_name: name, domain, enforced: !!body.enforced,
            updated_at: new Date().toISOString(), updated_by: OWNER };
    return { ...sso };
  }
  return api.put<SsoSettings>("/settings/security/sso", { body });
}

export async function deleteSso(): Promise<void> {
  if (!API_CONFIGURED) {
    seed();
    await pause(120);
    sso = { ...sso, configured: false, provider: null, provider_name: null, domain: null, enforced: false };
    return;
  }
  await api.delete("/settings/security/sso");
}

// ---- export ----------------------------------------------------------------------------------------

export async function listExports(): Promise<ExportList> {
  if (!API_CONFIGURED) { seed(); await pause(120); return { items: exports_.map((e) => ({ ...e })) }; }
  return api.get<ExportList>("/tenant/exports");
}

export async function requestExport(): Promise<TenantExport> {
  if (!API_CONFIGURED) {
    seed();
    await pause(200);
    const e: TenantExport = { ...exports_[0], id: `018f0000-0000-7000-8000-${Date.now().toString().slice(-12)}`,
      requested_at: new Date().toISOString(), ready_at: new Date().toISOString(), expires_at: hoursAhead(24), downloads: 0 };
    exports_ = [e, ...exports_];
    return e;
  }
  return api.post<TenantExport>("/tenant/exports");
}

export async function getExport(id: string): Promise<TenantExport> {
  if (!API_CONFIGURED) { seed(); await pause(80); const e = exports_.find((x) => x.id === id); if (e) return e; throw offline(); }
  return api.get<TenantExport>(`/tenant/exports/${enc(id)}`);
}

export function canDownload(): boolean {
  return API_CONFIGURED;
}

export function apiBase(): string | undefined {
  return process.env.NEXT_PUBLIC_INGEST_URL;
}

// ---- audit -----------------------------------------------------------------------------------------

export async function downloadAuditRange(since: string, until: string): Promise<string> {
  return exportAuditCsv({ since, until });
}

// ---- deletion --------------------------------------------------------------------------------------

export async function listDeletions(): Promise<DeletionList> {
  if (!API_CONFIGURED) { await pause(120); return { items: deletions.map((d) => ({ ...d })) }; }
  return api.get<DeletionList>("/tenant/deletion-requests");
}

export async function requestDeletion(body: DeletionIn): Promise<DeletionRequest> {
  if (!API_CONFIGURED) {
    await pause(200);
    if (body.confirm_name.trim() !== MOCK_NAME) {
      throw new ApiError("STORE_INVALID_INPUT", `type the organization name exactly to confirm (sample: ${MOCK_NAME})`, 422, null);
    }
    const now = new Date();
    const d: DeletionRequest = { id: `018f0000-0000-7000-8000-${now.getTime().toString().slice(-12)}`, status: "pending",
      requested_by: OWNER, reason: body.reason, requested_at: now.toISOString(), hold_until: hoursAhead(7 * 24),
      cancelled_by: null, cancelled_at: null };
    deletions = [d, ...deletions];
    return d;
  }
  return api.post<DeletionRequest>("/tenant/deletion-requests", { body });
}

export async function cancelDeletion(id: string): Promise<DeletionRequest> {
  if (!API_CONFIGURED) {
    await pause(150);
    deletions = deletions.map((d) => d.id === id ? { ...d, status: "cancelled", cancelled_by: OWNER, cancelled_at: new Date().toISOString() } : d);
    return deletions.find((d) => d.id === id)!;
  }
  return api.post<DeletionRequest>(`/tenant/deletion-requests/${enc(id)}/cancel`);
}

export { offline as offlineError };
