/** Partner integration services. Offline they run on an in-memory mock with the same rules. */
import { api, API_CONFIGURED } from "@/lib/api";
import { runJob } from "@/lib/api/jobs";
import type { JobState } from "@/lib/types";
import { MACHINES, mockPartners, seedPartners, type MockPartnerDb } from "./mock-partners";
import type { Connection, ConnectionPage, ConnectIn, CopiaRevision, LinkPage, MachineOption, PartnerFact, PartnerLink } from "./types";

let db: MockPartnerDb | null = null;
const mock = () => (db ??= seedPartners());
const enc = encodeURIComponent;

export async function listPartners(): Promise<ConnectionPage> {
  if (!API_CONFIGURED) return mockPartners.page(mock());
  return api.get<ConnectionPage>("/partners");
}

export async function connectPartner(body: ConnectIn): Promise<Connection> {
  if (!API_CONFIGURED) return mockPartners.connect(mock(), body);
  return api.post<Connection>("/partners", { body });
}

export async function disconnectPartner(id: string): Promise<Connection> {
  if (!API_CONFIGURED) return mockPartners.disconnect(mock(), id);
  return api.delete<Connection>(`/partners/${enc(id)}`);
}

/** Sync now and wait for the job (polls /jobs/{id}). Offline: instant. */
export async function runPartnerSync(id: string, onState?: (s: JobState) => void): Promise<void> {
  if (!API_CONFIGURED) {
    onState?.("running");
    mockPartners.sync(mock(), id);
    onState?.("succeeded");
    return;
  }
  await runJob(api, `/partners/${enc(id)}/sync`, new FormData(), { onState });
}

export async function listLinks(connectionId: string, review = true): Promise<LinkPage> {
  if (!API_CONFIGURED) return mockPartners.links(mock(), connectionId, review);
  return api.get<LinkPage>(`/partners/${enc(connectionId)}/links`, { query: { review, limit: 200 } });
}

export async function confirmLink(id: string, machineId?: string): Promise<PartnerLink> {
  if (!API_CONFIGURED) return mockPartners.confirm(mock(), id, machineId);
  return api.post<PartnerLink>(`/partner-links/${enc(id)}/confirm`, { body: machineId ? { machine_id: machineId } : {} });
}

export async function rejectLink(id: string): Promise<PartnerLink> {
  if (!API_CONFIGURED) return mockPartners.reject(mock(), id);
  return api.post<PartnerLink>(`/partner-links/${enc(id)}/reject`);
}

/** "View in Copia" for a PLC version; null when the version did not come from Copia. */
export async function versionInCopia(versionId: string): Promise<CopiaRevision | null> {
  try {
    if (!API_CONFIGURED) return mockPartners.versionInCopia(mock(), versionId);
    return await api.get<CopiaRevision>(`/plc-versions/${enc(versionId)}/copia`);
  } catch (e) {
    if ((e as { status?: number })?.status === 404) return null;
    throw e;
  }
}

/** SPARETECH values for one storeroom part, each with its citation. */
export async function partFacts(storeroomItemId: string): Promise<PartnerFact[]> {
  if (!API_CONFIGURED) return mockPartners.facts(mock(), storeroomItemId);
  return (await api.get<{ items: PartnerFact[] }>(`/storeroom-items/${enc(storeroomItemId)}/partner-facts`)).items;
}

/** SPARETECH values for a catalog number (spares and risk views): GET /partner-facts?catalog_number=. */
export async function catalogFacts(catalogNumber: string): Promise<PartnerFact[]> {
  if (!API_CONFIGURED) return mockPartners.factsForCatalog(mock(), catalogNumber);
  return (await api.get<{ items: PartnerFact[] }>("/partner-facts", { query: { catalog_number: catalogNumber } })).items;
}

/** Machines a person can map a Copia object to. */
export async function machineOptions(): Promise<MachineOption[]> {
  if (!API_CONFIGURED) return MACHINES;
  return (await api.get<{ items: MachineOption[] }>("/partner-machine-options")).items;
}
