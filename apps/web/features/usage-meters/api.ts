/** Usage PM service (brief 217). The rules that decide "due" and the forecast run on the API; offline (no API) it
 *  serves a labelled sample kept in memory. Read-only toward plant systems. */
import { api, API_CONFIGURED } from "@/lib/api";
import { sample } from "./sample";
import type { Meter, MeterKind, ReadingIn, UsagePlan, UsagePlanIn } from "./types";

const enc = encodeURIComponent;

export async function listUsagePlans(machineId?: string): Promise<UsagePlan[]> {
  if (!API_CONFIGURED) return sample.plans(machineId);
  const page = await api.get<{ items: UsagePlan[] }>("/usage-plans", { query: { machine_id: machineId, limit: 200 } });
  return page.items;
}

export async function getMeters(machineId: string): Promise<Meter[]> {
  if (!API_CONFIGURED) return sample.meters(machineId);
  return (await api.get<{ meters: Meter[] }>(`/machines/${enc(machineId)}/usage-meters`)).meters;
}

export async function createUsagePlan(machine: { id: string; name: string; line_id: string }, body: UsagePlanIn): Promise<void> {
  if (!API_CONFIGURED) { sample.create(machine.id, machine.name, machine.line_id, body); return; }
  await api.post(`/machines/${enc(machine.id)}/usage-plans`, { body });
}

export async function retireUsagePlan(id: string): Promise<void> {
  if (!API_CONFIGURED) { sample.retire(id); return; }
  await api.post(`/usage-plans/${enc(id)}/retire`);
}

export async function createSuggestedTicket(id: string, yourName: string): Promise<void> {
  if (!API_CONFIGURED) { sample.ticket(id); return; }
  await api.post(`/usage-plans/${enc(id)}/ticket`, { body: { your_name: yourName } });
}

export async function addReading(machineId: string, kind: MeterKind, body: ReadingIn): Promise<void> {
  if (!API_CONFIGURED) { sample.reading(machineId, kind, body); return; }
  await api.post(`/machines/${enc(machineId)}/usage-meters/${kind}/readings`, { body });
}

export async function getWarnPct(plantId: string): Promise<number> {
  if (!API_CONFIGURED) return 90;
  return (await api.get<{ warn_pct: number }>(`/plants/${enc(plantId)}/usage-settings`)).warn_pct;
}

export async function setWarnPct(plantId: string, warnPct: number): Promise<void> {
  if (!API_CONFIGURED) return;
  await api.put(`/plants/${enc(plantId)}/usage-settings`, { body: { warn_pct: warnPct } });
}
