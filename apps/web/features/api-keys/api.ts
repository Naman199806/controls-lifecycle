/** API key services (scope `admin`). Offline they run on an in-memory mock. */
import { api, API_CONFIGURED } from "@/lib/api";
import { fetchAll } from "@/lib/api/paginate";
import type { ApiKey, ApiKeyCreated, ApiKeyIn } from "@/lib/types";
import { mockKeys, seedKeys, type MockKeyDb } from "./mock-keys";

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

export async function revokeKey(id: string): Promise<void> {
  if (!API_CONFIGURED) return mockKeys.revoke(mock(), id);
  await api.delete(`/api-keys/${encodeURIComponent(id)}`);
}
