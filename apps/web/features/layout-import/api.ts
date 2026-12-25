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
  if (!API_CONFIGURED) return documentId === mockImport.backgroundId ? mockImport.backgroundSvg : mockPicture(documentId);
  const id = encodeURIComponent(documentId);
  const svg = (await api.get<{ svg: string }>(`${line(lineId)}/layout/background/${id}`)).svg;
  // A plan is lines and text. Nothing left of either means it is a photo or sketch (brief 343), which has its own route.
  if (svg.includes("<path") || svg.includes("<text")) return svg;
  return api.get<{ svg: string }>(`${line(lineId)}/layout-picture/${id}`).then((r) => r.svg, () => svg);
}

const pictureKey = (id: string) => `cl.mock-picture.${id}`;
function mockPicture(documentId: string): string | null {
  try { return window.sessionStorage.getItem(pictureKey(documentId)); } catch { return null; }
}

/** Keep a photo or sketch to trace (brief 343). `href` and `size` are only used by the offline sample. */
export async function savePicture(lineId: string, picture: Blob, href: string, [w, h]: [number, number]): Promise<string> {
  if (API_CONFIGURED) {
    const body = new FormData();
    body.set("file", picture, "picture.jpg");
    return (await api.post<{ document_id: string }>(`${line(lineId)}/layout-picture`, { form: body, timeoutMs: 60_000 })).document_id;
  }
  const id = crypto.randomUUID();
  try { window.sessionStorage.setItem(pictureKey(id), `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${w} ${h}"><image href="${href}" width="${w}" height="${h}"/></svg>`); } catch {}
  return id;
}
