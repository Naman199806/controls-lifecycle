/** Manuals services. Read-only toward plant systems: a manual is read, nothing is written back.
 *  Offline (no API configured) they run on the in-memory mock in ./mock. */
import { api, API_CONFIGURED, type JobCallbacks } from "@/lib/api";
import { runJob } from "@/lib/api/jobs";
import { mockManuals, seedManualDb, type MockManualDb } from "./mock";
import type { HandFault, HandPart, Manual, ManualJobResult, ManualList, ManualPageText, ManualPart, ManualPartPage } from "./types";

const enc = encodeURIComponent;
const pause = (ms: number) => new Promise((r) => setTimeout(r, ms));
let db: MockManualDb | null = null;
const mock = () => (db ??= seedManualDb());

export async function listManuals(machineId: string): Promise<Manual[]> {
  if (!API_CONFIGURED) { await pause(200); return [...mockManuals.list(mock(), machineId)]; }
  return (await api.get<ManualList>(`/machines/${enc(machineId)}/manuals`)).items;
}

/** Every row of the machine's manuals (review list and spare-parts list), following cursors. */
export async function listManualParts(machineId: string): Promise<ManualPart[]> {
  if (!API_CONFIGURED) { await pause(250); return mockManuals.parts(mock(), machineId).map((r) => ({ ...r })); }
  const out: ManualPart[] = [];
  let cursor: string | undefined;
  for (let i = 0; i < 20; i++) {
    const page = await api.get<ManualPartPage>(`/machines/${enc(machineId)}/manual-parts`, { query: { limit: 500, cursor } });
    out.push(...page.items);
    if (!page.next_cursor) break;
    cursor = page.next_cursor;
  }
  return out;
}

export async function getManualPage(machineId: string, documentId: string, page: number): Promise<ManualPageText> {
  if (!API_CONFIGURED) { await pause(150); return mockManuals.page(documentId, page); }
  return api.get<ManualPageText>(`/machines/${enc(machineId)}/manuals/${enc(documentId)}/pages/${page}`);
}

/** One page drawn as a picture (a data: URL). */
export async function getPagePicture(machineId: string, documentId: string, page: number): Promise<string> {
  if (!API_CONFIGURED) { await pause(150); return mockManuals.pagePicture(documentId, page); }
  return (await api.get<{ image: string }>(`/machines/${enc(machineId)}/manuals/${enc(documentId)}/pages/${page}/picture`)).image;
}

/** The place on a scanned page a value was read from. */
export async function getPlacePicture(machineId: string, id: string): Promise<string> {
  if (!API_CONFIGURED) { await pause(100); return mockManuals.placePicture(mock(), machineId, id); }
  return (await api.get<{ image: string }>(`/machines/${enc(machineId)}/manual-values/${enc(id)}/picture`)).image;
}

export async function addPartByHand(machineId: string, documentId: string, body: HandPart): Promise<void> {
  if (!API_CONFIGURED) { await pause(200); mockManuals.addPart(mock(), machineId, documentId, body); return; }
  await api.post(`/machines/${enc(machineId)}/manuals/${enc(documentId)}/parts`, { body });
}

export async function addFaultByHand(machineId: string, documentId: string, body: HandFault): Promise<void> {
  if (!API_CONFIGURED) { await pause(200); mockManuals.addFault(documentId, body); return; }
  await api.post(`/machines/${enc(machineId)}/manuals/${enc(documentId)}/fault-codes`, { body });
}

/** Go on with a scan whose reading stopped. */
export async function readScanAgain(machineId: string, documentId: string): Promise<void> {
  if (!API_CONFIGURED) return;
  await api.post(`/machines/${enc(machineId)}/manuals/${enc(documentId)}/read-scan`, {});
}

/** POST the PDF (202 + job), then poll the job until the rows are in the review list. */
export async function uploadManual(machineId: string, file: File, cb: JobCallbacks = {}): Promise<ManualJobResult> {
  if (!API_CONFIGURED) {
    for (const s of ["queued", "running"] as const) { cb.onState?.(s); await pause(450); }
    const r = mockManuals.upload(mock(), machineId, file.name, file.size);
    cb.onState?.("succeeded");
    return r;
  }
  const form = new FormData();
  form.append("file", file);
  const result = await runJob<ManualJobResult>(api, `/machines/${enc(machineId)}/manuals`, form, cb);
  if (result === null) throw new Error("This API cannot read manuals yet.");
  return result;
}

export async function confirmManualPart(machineId: string, id: string, manufacturer?: string): Promise<ManualPart> {
  if (!API_CONFIGURED) { await pause(250); return { ...mockManuals.confirm(mock(), machineId, id, manufacturer) }; }
  return api.post<ManualPart>(`/machines/${enc(machineId)}/manual-parts/${enc(id)}/confirm`,
    { body: manufacturer?.trim() ? { manufacturer: manufacturer.trim() } : {} });
}

export async function rejectManualPart(machineId: string, id: string, reason: string): Promise<ManualPart> {
  if (!API_CONFIGURED) { await pause(250); return { ...mockManuals.reject(mock(), machineId, id, reason) }; }
  return api.post<ManualPart>(`/machines/${enc(machineId)}/manual-parts/${enc(id)}/reject`, { body: { reason } });
}
