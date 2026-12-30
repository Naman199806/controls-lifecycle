/** Export, deletion and retention API calls (brief 303). Offline (no API configured) they run on synthetic sample data,
 *  so the page can be designed and screenshotted; downloads then explain that files come from the API. */
import { API_CONFIGURED, ApiError, api } from "@/lib/api";
import type {
  DeletionIn, DeletionList, DeletionRequest, ExportList, ReadingRetention, ReadingRetentionIn, RecordRetention,
  RecordRetentionIn, TenantExport,
} from "./types";

const enc = encodeURIComponent;
const pause = (ms: number) => new Promise((r) => setTimeout(r, ms));
const OWNER = "00000000-0000-4000-8000-00000000a001";
export const SAMPLE_COMPANY = "Acme Foods (sample)";

const hoursAgo = (h: number) => new Date(Date.now() - h * 3_600_000).toISOString();
const hoursAhead = (h: number) => new Date(Date.now() + h * 3_600_000).toISOString();
const sampleId = () => `018f0000-0000-7000-8000-${Date.now().toString().slice(-12)}`;

let exports_: TenantExport[] | null = null;
/** Sample state, built on first use (never at import: no clock during prerender). */
function sampleExports(): TenantExport[] {
  return (exports_ ??= [
    { id: "018f0000-0000-7000-8000-00000000e002", status: "ready", requested_by: OWNER, requested_at: hoursAgo(2),
      ready_at: hoursAgo(2), expires_at: hoursAhead(166), expired: false, size_bytes: 48_211_456, table_count: 292,
      file_count: 214, error: null, downloads: 1, download_url: "/tenant/exports/018f0000-0000-7000-8000-00000000e002/download?t=sample" },
    { id: "018f0000-0000-7000-8000-00000000e001", status: "ready", requested_by: OWNER, requested_at: hoursAgo(26 * 24),
      ready_at: hoursAgo(26 * 24), expires_at: hoursAgo(19 * 24), expired: true, size_bytes: 41_903_104, table_count: 290,
      file_count: 198, error: null, downloads: 2, download_url: null },
  ]);
}
let deletions: DeletionRequest[] = [];

// ---- export ----------------------------------------------------------------------------------------

export async function listExports(): Promise<ExportList> {
  if (!API_CONFIGURED) { await pause(120); return { items: sampleExports().map((e) => ({ ...e })) }; }
  return api.get<ExportList>("/tenant/exports");
}

export async function requestExport(): Promise<TenantExport> {
  if (!API_CONFIGURED) {
    await pause(200);
    const e: TenantExport = { ...sampleExports()[0], id: sampleId(), requested_at: new Date().toISOString(),
      ready_at: new Date().toISOString(), expires_at: hoursAhead(168), downloads: 0 };
    exports_ = [e, ...sampleExports()];
    return e;
  }
  return api.post<TenantExport>("/tenant/exports");
}

export function canDownload(): boolean {
  return API_CONFIGURED;
}

export function apiBase(): string | undefined {
  return process.env.NEXT_PUBLIC_INGEST_URL;
}

// ---- deletion --------------------------------------------------------------------------------------

export async function listDeletions(): Promise<DeletionList> {
  if (!API_CONFIGURED) { await pause(120); return { items: deletions.map((d) => ({ ...d })) }; }
  return api.get<DeletionList>("/tenant/deletion-requests");
}

export async function requestDeletion(body: DeletionIn): Promise<DeletionRequest> {
  if (!API_CONFIGURED) {
    await pause(200);
    if (body.confirm_name.trim() !== SAMPLE_COMPANY) {
      throw new ApiError("STORE_INVALID_INPUT", `type the organization name exactly to confirm (sample: ${SAMPLE_COMPANY})`, 422, null);
    }
    const d: DeletionRequest = { id: sampleId(), status: "pending", requested_by: OWNER, reason: body.reason,
      requested_at: new Date().toISOString(), hold_until: hoursAhead(7 * 24), cancelled_by: null, cancelled_at: null,
      approved_by: null, approved_at: null, you_requested: true };
    deletions = [d, ...deletions];
    return d;
  }
  return api.post<DeletionRequest>("/tenant/deletion-requests", { body });
}

export async function approveDeletion(id: string): Promise<DeletionRequest> {
  if (!API_CONFIGURED) throw new ApiError("OFFLINE", "Sample data: a second admin approves in the connected app.", 0, null);
  return api.post<DeletionRequest>(`/tenant/deletion-requests/${enc(id)}/approve`);
}

export async function cancelDeletion(id: string): Promise<DeletionRequest> {
  if (!API_CONFIGURED) {
    await pause(150);
    deletions = deletions.map((d) => d.id === id ? { ...d, status: "cancelled", cancelled_by: OWNER, cancelled_at: new Date().toISOString() } : d);
    return deletions.find((d) => d.id === id)!;
  }
  return api.post<DeletionRequest>(`/tenant/deletion-requests/${enc(id)}/cancel`);
}

// ---- retention -------------------------------------------------------------------------------------

let readings: ReadingRetention = { raw_days: 30, minute_days: 395, hour_days: null, is_default: true, lines: [] };
const readingLines = (r: ReadingRetention): ReadingRetention => ({
  ...r, lines: [
    { data: "Raw readings", kept: `${r.raw_days} days`, detail: "Every value as it was read from the plant, then deleted. A live signal keeps its newest value and the one in force at the limit." },
    { data: "Per-minute values", kept: `${r.minute_days} days`, detail: "Count, average, minimum and maximum for each tag and minute." },
    { data: "Per-hour values", kept: r.hour_days === null ? "kept" : `kept for ${r.hour_days} days`, detail: "The same figures per hour, for long trends." },
  ],
});

let records: RecordRetention = { audit_days: 2555, photo_days: null, lines: [] };
const recordLines = (r: RecordRetention): RecordRetention => ({
  ...r, lines: [
    { data: "Photos", kept: r.photo_days === null ? "kept" : `${r.photo_days} days`, detail: "Floor, stop, round and ticket photos." },
    { data: "Audit log", kept: `${r.audit_days} days`, detail: "Who did what and when. Never less than one year." },
  ],
});

export async function getReadingRetention(): Promise<ReadingRetention> {
  if (!API_CONFIGURED) { await pause(100); return readingLines(readings); }
  return api.get<ReadingRetention>("/settings/data-retention");
}

export async function putReadingRetention(body: ReadingRetentionIn): Promise<ReadingRetention> {
  if (!API_CONFIGURED) { await pause(120); readings = { ...readings, ...body, is_default: false }; return readingLines(readings); }
  return api.put<ReadingRetention>("/settings/data-retention", { body });
}

export async function getRecordRetention(): Promise<RecordRetention> {
  if (!API_CONFIGURED) { await pause(100); return recordLines(records); }
  return api.get<RecordRetention>("/settings/record-retention");
}

export async function putRecordRetention(body: RecordRetentionIn): Promise<RecordRetention> {
  if (!API_CONFIGURED) {
    await pause(120);
    records = { ...records, audit_days: body.audit_days, photo_days: body.photo_days ?? null };
    return recordLines(records);
  }
  return api.put<RecordRetention>("/settings/record-retention", { body });
}
