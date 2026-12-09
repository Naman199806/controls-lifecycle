/** Troubleshooting services. Read-only toward plant systems: nothing here writes to a PLC, MES or CMMS.
 *  Offline (no API configured) they run on the in-memory mock in ./mock. */
import { api, API_CONFIGURED, type JobCallbacks } from "@/lib/api";
import { runJob } from "@/lib/api/jobs";
import { MOCK_LIBRARY, mockAnswer, mockUpload } from "./mock";
import type { FaultCode, FaultCodeList, FaultJobResult, FaultProposalPage, TroubleshootAnswer } from "./types";
import { MOCK_BULLETIN, mockFixes } from "./fixes-mock";
import type { BulletinAlert, Fixes } from "./fixes-types";

const enc = encodeURIComponent;
const pause = (ms: number) => new Promise((r) => setTimeout(r, ms));

export async function askTroubleshoot(machineId: string, faultCode: string, question: string, language: string = "en"): Promise<TroubleshootAnswer> {
  const body = { fault_code: faultCode.trim() || null, question: question.trim() || null, language };
  if (!API_CONFIGURED) { await pause(600); return mockAnswer(machineId, faultCode, question); }
  return api.post<TroubleshootAnswer>(`/machines/${enc(machineId)}/troubleshoot`, { body });
}

export async function listFaultCodes(machineId: string): Promise<FaultCode[]> {
  if (!API_CONFIGURED) { await pause(200); return MOCK_LIBRARY.map((f) => ({ ...f })); }
  return (await api.get<FaultCodeList>(`/machines/${enc(machineId)}/fault-codes`)).items;
}

export async function countPendingFaultCodes(machineId: string): Promise<number> {
  if (!API_CONFIGURED) { await pause(200); return 2; }
  const page = await api.get<FaultProposalPage>(`/machines/${enc(machineId)}/fault-codes/proposals`,
    { query: { status: "proposed", limit: 500 } });
  return page.items.length;
}

/** POST the PDF (202 + job), then poll until its fault codes are in the review queue. */
export async function uploadFaultManual(machineId: string, file: File, cb: JobCallbacks = {}): Promise<FaultJobResult> {
  if (!API_CONFIGURED) {
    for (const s of ["queued", "running"] as const) { cb.onState?.(s); await pause(450); }
    cb.onState?.("succeeded");
    return mockUpload(machineId, file.name);
  }
  const form = new FormData();
  form.append("file", file);
  const result = await runJob<FaultJobResult>(api, `/machines/${enc(machineId)}/fault-codes/manuals`, form, cb);
  if (result === null) throw new Error("This API cannot read fault codes yet.");
  return result;
}

/** The ranked fixes for a fault on a machine (brief 108): OEM entries, plant fixes, manual pages, plus SOPs and bulletins. */
export async function getFixes(machineId: string, code: string): Promise<Fixes> {
  const c = code.trim();
  if (!API_CONFIGURED) { await pause(250); return mockFixes(machineId, c || null); }
  return api.get<Fixes>(`/machines/${enc(machineId)}/fixes`, { query: { code: c || undefined } });
}

/** Acknowledge (read, will act) or dismiss (does not apply here) a bulletin alert. Nothing is written to the machine. */
export async function decideBulletin(alertId: string, status: "acknowledged" | "dismissed"): Promise<BulletinAlert> {
  if (!API_CONFIGURED) { await pause(150); return { ...MOCK_BULLETIN, id: alertId, status, decided_at: new Date().toISOString() }; }
  return api.post<BulletinAlert>(`/bulletin-alerts/${enc(alertId)}/decision`, { body: { status } });
}
