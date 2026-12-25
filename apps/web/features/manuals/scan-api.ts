/** Pictures of pages, hand entry and reading a scan again (brief 332): only the manual screens import this. */
import { api, API_CONFIGURED } from "@/lib/api";
import { mock } from "./api";
import { mockScans } from "./scan-mock";
import type { HandFault, HandPart } from "./types";

const enc = encodeURIComponent;
const pause = (ms: number) => new Promise((r) => setTimeout(r, ms));

/** One page drawn as a picture (a data: URL). */
export async function getPagePicture(machineId: string, documentId: string, page: number): Promise<string> {
  if (!API_CONFIGURED) { await pause(150); return mockScans.pagePicture(documentId, page); }
  return (await api.get<{ image: string }>(`/machines/${enc(machineId)}/manuals/${enc(documentId)}/pages/${page}/picture`)).image;
}

/** The place on a scanned page a value was read from. */
export async function getPlacePicture(machineId: string, id: string): Promise<string> {
  if (!API_CONFIGURED) { await pause(100); return mockScans.placePicture(mock(), machineId, id); }
  return (await api.get<{ image: string }>(`/machines/${enc(machineId)}/manual-values/${enc(id)}/picture`)).image;
}

export async function addPartByHand(machineId: string, documentId: string, body: HandPart): Promise<void> {
  if (!API_CONFIGURED) { await pause(200); mockScans.addPart(mock(), machineId, documentId, body); return; }
  await api.post(`/machines/${enc(machineId)}/manuals/${enc(documentId)}/parts`, { body });
}

export async function addFaultByHand(machineId: string, documentId: string, body: HandFault): Promise<void> {
  if (!API_CONFIGURED) { await pause(200); mockScans.addFault(documentId, body); return; }
  await api.post(`/machines/${enc(machineId)}/manuals/${enc(documentId)}/fault-codes`, { body });
}

/** Go on with a scan whose reading stopped. */
export async function readScanAgain(machineId: string, documentId: string): Promise<void> {
  if (!API_CONFIGURED) return;
  await api.post(`/machines/${enc(machineId)}/manuals/${enc(documentId)}/read-scan`, {});
}
