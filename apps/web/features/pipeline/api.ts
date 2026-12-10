/** Founder pipeline calls (brief 142). Platform admins only (scope `admin`). Offline (no API configured) they run on
 *  ./mock. Nothing here sends a message to anyone: the AI draft is shown to copy. */
import { API_CONFIGURED, ApiError, api, createClient } from "@/lib/api";
import { fetchAll } from "@/lib/api/paginate";
import {
  MOCK_OPTIONS, mockCreate, mockCsv, mockDelete, mockDraft, mockImport, mockLinks, mockList, mockPark, mockStage, mockSummary, mockUpdate,
} from "./mock";
import type { HandStage, LinksIn, OutreachDraft, PipelineImport, PipelineOptions, PipelineSummary, Prospect, ProspectIn } from "./types";

const enc = encodeURIComponent;
const pause = (ms: number) => new Promise((r) => setTimeout(r, ms));
const P = "/admin/pipeline";

export async function listProspects(): Promise<Prospect[]> {
  if (!API_CONFIGURED) { await pause(250); return mockList(); }
  return fetchAll<Prospect>((p, o) => api.get(p, o), `${P}/prospects`, 200);
}

export async function getSummary(): Promise<PipelineSummary> {
  if (!API_CONFIGURED) { await pause(150); return mockSummary(); }
  return api.get<PipelineSummary>(`${P}/summary`);
}

export async function getOptions(): Promise<PipelineOptions> {
  if (!API_CONFIGURED) { await pause(80); return MOCK_OPTIONS; }
  return api.get<PipelineOptions>(`${P}/options`);
}

export async function createProspect(body: ProspectIn): Promise<Prospect> {
  if (!API_CONFIGURED) { await pause(150); return mockCreate(body); }
  return api.post<Prospect>(`${P}/prospects`, { body });
}

export async function updateProspect(id: string, body: ProspectIn): Promise<Prospect> {
  if (!API_CONFIGURED) { await pause(150); return mockUpdate(id, body as Partial<Prospect>); }
  return api.put<Prospect>(`${P}/prospects/${enc(id)}`, { body });
}

export async function deleteProspect(id: string): Promise<void> {
  if (!API_CONFIGURED) { await pause(100); mockDelete(id); return; }
  await api.delete(`${P}/prospects/${enc(id)}`);
}

export async function setStage(id: string, stage: HandStage): Promise<Prospect> {
  if (!API_CONFIGURED) { await pause(120); return mockStage(id, stage); }
  return api.post<Prospect>(`${P}/prospects/${enc(id)}/stage`, { body: { stage } });
}

export async function parkProspect(id: string, reason: string): Promise<Prospect> {
  if (!API_CONFIGURED) { await pause(120); return mockPark(id, reason); }
  return api.post<Prospect>(`${P}/prospects/${enc(id)}/not-now`, { body: { reason } });
}

export async function unparkProspect(id: string): Promise<Prospect> {
  if (!API_CONFIGURED) { await pause(120); return mockPark(id, null); }
  return api.delete<Prospect>(`${P}/prospects/${enc(id)}/not-now`);
}

export async function setLinks(id: string, body: LinksIn): Promise<Prospect> {
  if (!API_CONFIGURED) { await pause(120); return mockLinks(id, body); }
  return api.put<Prospect>(`${P}/prospects/${enc(id)}/links`, { body });
}

export async function draftMessage(p: Prospect): Promise<OutreachDraft> {
  if (!API_CONFIGURED) { await pause(400); return mockDraft(p); }
  return api.post<OutreachDraft>(`${P}/prospects/${enc(p.id)}/draft`);
}

export async function importCsv(csv: string): Promise<PipelineImport> {
  if (!API_CONFIGURED) { await pause(200); return mockImport(csv); }
  return api.post<PipelineImport>(`${P}/import`, { body: { csv } });
}

function save(blob: Blob, name: string) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 10_000);
}

/** Every prospect as CSV, through the shared client (auth and request id headers), then a browser download. */
export async function exportCsv(): Promise<string> {
  if (!API_CONFIGURED) {
    await pause(100);
    save(new Blob([mockCsv()], { type: "text/csv" }), "racklore-pipeline-sample.csv");
    return "racklore-pipeline-sample.csv";
  }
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
  });
  await client.get(`${P}/export.csv`);
  if (!blob) throw new ApiError("NOT_FOUND", "Nothing to download", 404, null);
  const name = /filename="([^"]+)"/.exec(disposition ?? "")?.[1] ?? "racklore-pipeline.csv";
  save(blob, name);
  return name;
}
