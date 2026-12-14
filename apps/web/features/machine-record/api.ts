/** Machine record services (brief 197). Offline (no API configured) the same calls run against ./mock. Everything is
 *  typed, linked or imported by a person; the web never reads a PLC and never decides compatibility. */
import { api, API_CONFIGURED } from "@/lib/api";
import { listMachines } from "@/features/plants/api";
import * as mock from "./mock";
import type { DocKind, FaultCodeIn, FaultCodesResult, LineMachineRecord, MachineRecordData, RecordChange, RecordPatch } from "./types";

const enc = encodeURIComponent;
const pause = (ms: number) => new Promise((r) => setTimeout(r, ms));

export async function getRecord(machineId: string): Promise<MachineRecordData> {
  if (!API_CONFIGURED) { await pause(80); return mock.getRecord(machineId); }
  return api.get<MachineRecordData>(`/machines/${enc(machineId)}/record`);
}

export async function saveRecord(machineId: string, patch: RecordPatch, yourName?: string): Promise<MachineRecordData> {
  if (!API_CONFIGURED) { await pause(120); return mock.patchRecord(machineId, patch, yourName || null); }
  return api.patch<MachineRecordData>(`/machines/${enc(machineId)}/record`, { body: { ...patch, your_name: yourName || null } });
}

export async function addDocument(machineId: string, body: { kind: DocKind; title: string; link?: string; reference?: string }, yourName?: string): Promise<MachineRecordData> {
  if (!API_CONFIGURED) { await pause(80); return mock.addDocument(machineId, body, yourName || null); }
  return api.post<MachineRecordData>(`/machines/${enc(machineId)}/record/documents`, { body: { ...body, your_name: yourName || null } });
}

export async function removeDocument(machineId: string, documentId: string, yourName?: string): Promise<void> {
  if (!API_CONFIGURED) { mock.removeDocument(machineId, documentId, yourName || null); return; }
  await api.delete(`/machine-record/documents/${enc(documentId)}`, { query: { your_name: yourName || undefined } });
}

export async function importFaultCodes(machineId: string, items: FaultCodeIn[], yourName?: string): Promise<FaultCodesResult> {
  if (!API_CONFIGURED) { await pause(120); return mock.upsertFaultCodes(machineId, items, yourName || null); }
  return api.post<FaultCodesResult>(`/machines/${enc(machineId)}/record/fault-codes`, { body: { items, your_name: yourName || null } });
}

export async function removeFaultCode(machineId: string, faultCodeId: string, yourName?: string): Promise<void> {
  if (!API_CONFIGURED) { mock.removeFaultCode(machineId, faultCodeId, yourName || null); return; }
  await api.delete(`/machine-record/fault-codes/${enc(faultCodeId)}`, { query: { your_name: yourName || undefined } });
}

export async function copyRecordFrom(machineId: string, sourceMachineId: string, yourName?: string): Promise<MachineRecordData> {
  if (!API_CONFIGURED) { await pause(150); return mock.copyRecord(machineId, sourceMachineId, yourName || null); }
  return api.post<MachineRecordData>(`/machines/${enc(machineId)}/record/copy`, { body: { source_machine_id: sourceMachineId, your_name: yourName || null } });
}

export async function listRecordChanges(machineId: string): Promise<RecordChange[]> {
  if (!API_CONFIGURED) { await pause(60); return mock.listChanges(machineId); }
  return api.get<RecordChange[]>(`/machines/${enc(machineId)}/record/changes`);
}

/** Every machine of a line with its record, for the line's completeness view. */
export async function getLineRecords(lineId: string): Promise<LineMachineRecord[]> {
  if (!API_CONFIGURED) {
    const ms = await listMachines(lineId);
    return ms.map((m) => ({ machine_id: m.id, name: m.name, criticality: m.criticality ?? null, record: mock.getRecord(m.id) }));
  }
  return api.get<LineMachineRecord[]>(`/lines/${enc(lineId)}/machine-records`);
}
