/** Asset register services. Read-only toward the CMMS: we import its exports, never write back.
 *  Offline (no API configured) they run on the browser-only mock in ./mock. */
import { api, API_CONFIGURED, type JobCallbacks } from "@/lib/api";
import { runJob } from "@/lib/api/jobs";
import type { JobAccepted } from "@/lib/types";
import { optionFields } from "./logic";
import { mockAccept, mockImport, mockPreview, mockProposals, mockUnmatched } from "./mock";
import type {
  AcceptResult, AssetImport, AssetMachinePage, AssetPreview, AssetProposalPage, ImportOptions,
} from "./types";

const enc = encodeURIComponent;
const pause = (ms: number) => new Promise((r) => setTimeout(r, ms));
const isXlsx = (f: File) => /\.xlsx$/i.test(f.name);

function form(file: File, o: ImportOptions): FormData {
  const f = new FormData();
  f.append("file", file);
  for (const [k, v] of Object.entries(optionFields(o))) f.append(k, v);
  return f;
}

export async function previewAssets(file: File, o: ImportOptions): Promise<AssetPreview> {
  if (!API_CONFIGURED) { await pause(250); return mockPreview(isXlsx(file) ? null : await file.text(), o); }
  return api.post<AssetPreview>("/assets/preview", { form: form(file, o) });
}

/** Small files import synchronously (200); large ones come back as a job (202) that we poll. */
export async function importAssets(file: File, o: ImportOptions, cb: JobCallbacks = {},
  deviceRows: Record<string, string> = {}): Promise<AssetImport> {
  if (!API_CONFIGURED) {
    for (const s of ["queued", "running"] as const) { cb.onState?.(s); await pause(350); }
    cb.onState?.("succeeded");
    return mockImport(file.name, isXlsx(file) ? null : await file.text(), o);
  }
  const body = form(file, o);
  if (Object.keys(deviceRows).length) body.append("device_rows", JSON.stringify(deviceRows));
  const first = await api.post<AssetImport | JobAccepted>("/assets/import", { form: body, signal: cb.signal });
  if (!("job_id" in first)) return first;
  const accepted = first;
  const result = await runJob<AssetImport>(
    { get: (p, opt) => api.get(p, opt), post: async <T,>() => accepted as unknown as T },
    "/assets/import", body, cb);
  if (result === null) throw new Error("The import job could not be started.");
  return result;
}

export async function listAssetProposals(importId?: string): Promise<AssetProposalPage> {
  if (!API_CONFIGURED) { await pause(250); return { items: mockProposals(), next_cursor: null }; }
  return api.get<AssetProposalPage>("/assets/proposals", { query: { limit: 100, import_id: importId } });
}

export async function listUnmatchedAssets(importId?: string): Promise<AssetMachinePage> {
  if (!API_CONFIGURED) { await pause(250); return { items: mockUnmatched(), next_cursor: null }; }
  return api.get<AssetMachinePage>("/assets/unmatched", { query: { limit: 100, import_id: importId } });
}

export async function acceptAssetProposal(id: string,
  fix: { manufacturer?: string; model?: string; category?: string } = {}): Promise<AcceptResult> {
  if (!API_CONFIGURED) { await pause(250); return mockAccept(id, fix); }
  return api.post<AcceptResult>(`/assets/proposals/${enc(id)}/accept`, { body: fix });
}
