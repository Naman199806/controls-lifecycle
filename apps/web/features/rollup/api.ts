/** Plant and company roll-up client (brief 219). Read-only toward plant systems; offline it runs on ./mock. */
import { API_CONFIGURED, api } from "../../lib/api";
import { sampleCompany, sampleOperations, samplePlant } from "./mock";
import type { CompanyOverview, OperationsPerson, PlantOverview } from "./types";

const enc = encodeURIComponent;
const pause = () => new Promise((r) => setTimeout(r, 120));

export async function getPlantOverview(plantId: string): Promise<PlantOverview> {
  if (!API_CONFIGURED) { await pause(); return samplePlant(plantId); }
  return api.get<PlantOverview>(`/plants/${enc(plantId)}/overview`);
}

export async function getCompanyOverview(): Promise<CompanyOverview> {
  if (!API_CONFIGURED) { await pause(); return sampleCompany(); }
  return api.get<CompanyOverview>("/company/overview");
}

/** Admins only: a 403 means "not an admin", and the card is not shown. */
export async function getOperations(): Promise<OperationsPerson[]> {
  if (!API_CONFIGURED) { await pause(); return sampleOperations(); }
  return (await api.get<{ people: OperationsPerson[] }>("/company/operations")).people;
}

export async function setOperations(userId: string, on: boolean): Promise<OperationsPerson[]> {
  if (!API_CONFIGURED) { await pause(); return sampleOperations(userId, on); }
  const path = `/company/operations/${enc(userId)}`;
  const out = on ? await api.put<{ people: OperationsPerson[] }>(path) : await api.delete<{ people: OperationsPerson[] }>(path);
  return out.people;
}
