/** Test on one machine (brief 374). The writes store a run and what a person tapped, in Racklore only. Nothing goes to a
 *  plant system. Offline (no API configured) everything runs on ./sample. */
import { api, API_CONFIGURED } from "@/lib/api";
import type { components } from "@/lib/api/schema";
import { sample } from "./sample";

export type Report = components["schemas"]["MachineTestReport"];
export type Run = components["schemas"]["MachineTestRun"];
export type Line = components["schemas"]["MachineTestLine"];
export type Stop = components["schemas"]["MachineTestStop"];
export type Limits = components["schemas"]["MachineTestLimits"];
export type TapKind = components["schemas"]["MachineTestTap"]["kind"];
export type StartBody = { machine_id: string; person_name: string; minutes: number; plc_cycle_s?: number };
export type TapBody = { id: string; kind: TapKind; value?: number; ago_s: number };

const enc = encodeURIComponent;

export async function listRuns(connectionId: string): Promise<Run[]> {
  if (!API_CONFIGURED) return sample.list(connectionId);
  return (await api.get<{ items: Run[] }>(`/connections/${enc(connectionId)}/machine-tests`)).items;
}

export async function startRun(connectionId: string, body: StartBody, machineName: string): Promise<Report> {
  if (!API_CONFIGURED) return sample.start(connectionId, body, machineName);
  return api.post<Report>(`/connections/${enc(connectionId)}/machine-tests`, { body });
}

export async function getRun(id: string): Promise<Report> {
  if (!API_CONFIGURED) return sample.get(id);
  return api.get<Report>(`/machine-tests/${enc(id)}`);
}

export async function sendTap(id: string, body: TapBody): Promise<Report> {
  if (!API_CONFIGURED) return sample.tap(id, body);
  return api.post<Report>(`/machine-tests/${enc(id)}/taps`, { body });
}

export async function stopRun(id: string): Promise<Report> {
  if (!API_CONFIGURED) return sample.stop(id);
  return api.post<Report>(`/machine-tests/${enc(id)}/stop`);
}
