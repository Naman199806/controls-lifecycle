/** Brief 308's import routes and 317's background routes. Offline (no API configured) they run on ./mock. */
import { api, API_CONFIGURED } from "@/lib/api";
import type { JobStatus } from "@/lib/types";
import { mockImport } from "./mock";
import type { ConfirmBody, Confirmed, Preview } from "./types";

type Machines = ReadonlyArray<{ id: string; name: string }>;
const line = (lineId: string) => `/lines/${encodeURIComponent(lineId)}`;

function form(file: File | null, units: string, layers: string, jobId?: string): FormData {
  const f = new FormData();
  if (jobId) f.set("job_id", jobId);
  else if (file) f.set("file", file);
  if (units) f.set("units", units);
  if (layers.trim()) f.set("machine_layers", layers.trim());
  return f;
}

/** The preview at once, or the job that is reading a large drawing. */
export async function preview(lineId: string, file: File, units: string, layers: string, machines: Machines): Promise<{ preview: Preview } | { jobId: string }> {
  if (!API_CONFIGURED) return { preview: mockImport.preview(machines) };
  const got = await api.post<Preview | { job_id: string }>(`${line(lineId)}/layout-import/preview`, { form: form(file, units, layers), timeoutMs: 120_000 });
  return "job_id" in got ? { jobId: got.job_id } : { preview: got };
}

export const jobStatus = (jobId: string) => api.get<JobStatus>(`/jobs/${encodeURIComponent(jobId)}`);

export async function confirm(lineId: string, body: ConfirmBody): Promise<Confirmed> {
  if (!API_CONFIGURED) return mockImport.confirm(body);
  return (await api.post<{ drawing: Confirmed }>(`${line(lineId)}/layout-import/confirm`, { body })).drawing;
}

/** Keep the drawing behind the layout. The server reads the file (or the job's result) itself. */
export async function saveBackground(lineId: string, file: File | null, units: string, layers: string, jobId?: string, unticked: string[] = []): Promise<string> {
  if (!API_CONFIGURED) return mockImport.backgroundId;
  const body = form(file, units, layers, jobId);
  if (unticked.length) body.set("unticked", unticked.join(","));
  return (await api.post<{ document_id: string }>(`${line(lineId)}/layout/background`, { form: body })).document_id;
}

export async function getBackground(lineId: string, documentId: string): Promise<string | null> {
  if (!API_CONFIGURED) return documentId === mockImport.backgroundId ? mockImport.backgroundSvg : null;
  return (await api.get<{ svg: string }>(`${line(lineId)}/layout/background/${encodeURIComponent(documentId)}`)).svg;
}
