/** API key services (scope `admin`). Offline they run on an in-memory mock. */
import { api, API_CONFIGURED } from "@/lib/api";
import { fetchAll } from "@/lib/api/paginate";
import { listLines, listPlants } from "@/features/plants/api";
import type { ApiKey, ApiKeyCreated, ApiKeyIn } from "@/lib/types";
import { mockKeys, seedKeys, type MockKeyDb } from "./mock-keys";

export type LineChoice = { id: string; name: string };

let db: MockKeyDb | null = null;
const mock = () => (db ??= seedKeys());

export async function listKeys(): Promise<ApiKey[]> {
  if (!API_CONFIGURED) return mockKeys.list(mock()).map((k) => ({ ...k }));
  return fetchAll<ApiKey>(api.get, "/api-keys");
}

export async function createKey(body: ApiKeyIn): Promise<ApiKeyCreated> {
  if (!API_CONFIGURED) return mockKeys.create(mock(), body);
  return api.post<ApiKeyCreated>("/api-keys", { body });
}

export async function setKeyLines(id: string, line_ids: string[]): Promise<void> {
  if (!API_CONFIGURED) return mockKeys.setLines(mock(), id, line_ids);
  await api.patch(`/api-keys/${encodeURIComponent(id)}`, { body: { line_ids } });
}

export async function revokeKey(id: string): Promise<void> {
  if (!API_CONFIGURED) return mockKeys.revoke(mock(), id);
  await api.delete(`/api-keys/${encodeURIComponent(id)}`);
}

/** Every line of the company, named "Plant · Line". */
export async function lineChoices(): Promise<LineChoice[]> {
  const plants = await listPlants();
  const each = await Promise.all(plants.map(async (p) => (await listLines(p.id)).map((l) => ({ id: l.id, name: `${p.name} · ${l.name}` }))));
  return each.flat();
}
