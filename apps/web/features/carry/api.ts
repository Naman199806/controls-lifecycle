/** Calls of brief 359 (services/api routes/carry.py). Offline build (no API configured): sample data from ./mock,
 *  labelled on the screen. Read-only toward plant systems. */
import { api, API_CONFIGURED } from "@/lib/api";
import * as mock from "./mock";
import type { Answer, CarriedOver, Carry, CarryIn, HandoverKind, Repair, RepairState, SourceKind } from "./types";

const enc = encodeURIComponent;

export async function getCarry(kind: HandoverKind, id: string, signed: boolean): Promise<Carry> {
  if (!API_CONFIGURED) return mock.mockCarry(kind, id, signed);
  return api.get<Carry>(`/handover-carry/${kind}/${enc(id)}`);
}

export async function putCarry(kind: HandoverKind, id: string, body: CarryIn): Promise<Carry> {
  if (!API_CONFIGURED) return mock.mockPut(kind, id, body);
  return api.put<Carry>(`/handover-carry/${kind}/${enc(id)}`, { body });
}

export async function getRepairState(kind: SourceKind, id: string): Promise<RepairState> {
  if (!API_CONFIGURED) return mock.mockState(kind, id);
  return api.get<RepairState>(`/repairs/${kind}/${enc(id)}`);
}

export async function answerRepair(kind: SourceKind, id: string, answer: Answer, yourName: string): Promise<RepairState> {
  if (!API_CONFIGURED) return mock.mockAnswer(kind, id, answer, yourName);
  return api.put<RepairState>(`/repairs/${kind}/${enc(id)}`, { body: { answer, your_name: yourName } });
}

export async function closeRepair(id: string, how: "replaced" | "accepted", reason: string, yourName: string): Promise<Repair> {
  if (!API_CONFIGURED) return mock.mockClose(id, how, reason, yourName);
  return api.post<Repair>(`/repairs/${enc(id)}/close`, { body: { how, reason, your_name: yourName } });
}

export async function getOpenRepairs(of: { lineId: string } | { machineId: string }): Promise<Repair[]> {
  if (!API_CONFIGURED) return mock.mockOpenRepairs();
  const path = "lineId" in of ? `/lines/${enc(of.lineId)}/repairs` : `/machines/${enc(of.machineId)}/repairs`;
  return (await api.get<{ items: Repair[] }>(path)).items;
}

export async function getCarriedOver(lineId: string): Promise<CarriedOver> {
  if (!API_CONFIGURED) return mock.mockCarriedOver();
  return api.get<CarriedOver>(`/lines/${enc(lineId)}/carried-over`);
}
