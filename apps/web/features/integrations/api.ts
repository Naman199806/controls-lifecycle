/** Integration services (scope `admin`). Offline they run on an in-memory mock. */
import { api, API_CONFIGURED } from "@/lib/api";
import { mockIntegrations, seedIntegrations, type MockIntegrationDb } from "./mock-integrations";
import type { ConnectIn, Integration, IntegrationPage, IntegrationTestIn, IntegrationTestOut, SyncAccepted } from "./types";
import { runJob } from "@/lib/api/jobs";
import type { JobState } from "@/lib/types";

let db: MockIntegrationDb | null = null;
const mock = () => (db ??= seedIntegrations());

export async function listIntegrations(): Promise<IntegrationPage> {
  if (!API_CONFIGURED) return mockIntegrations.page(mock());
  return api.get<IntegrationPage>("/integrations");
}

export async function connectIntegration(body: ConnectIn): Promise<Integration> {
  if (!API_CONFIGURED) return mockIntegrations.connect(mock(), body);
  return api.post<Integration>("/integrations", { body });
}

/** Read-only test of a key (counts and field names only). A vendor refusal is `ok: false`, not a throw. */
export async function testConnection(body: IntegrationTestIn): Promise<IntegrationTestOut> {
  if (!API_CONFIGURED) return mockIntegrations.test(mock(), body);
  return api.post<IntegrationTestOut>("/integrations/test", { body });
}

export async function syncNow(id: string): Promise<SyncAccepted> {
  if (!API_CONFIGURED) return mockIntegrations.sync(mock(), id);
  return api.post<SyncAccepted>(`/integrations/${encodeURIComponent(id)}/sync`);
}

export async function disconnectIntegration(id: string): Promise<Integration> {
  if (!API_CONFIGURED) return mockIntegrations.disconnect(mock(), id);
  return api.delete<Integration>(`/integrations/${encodeURIComponent(id)}`);
}

/** Sync now and wait for the job (polls /jobs/{id} with backoff, up to 2 min). Offline: instant. */
export async function runSync(id: string, onState?: (state: JobState) => void): Promise<void> {
  if (!API_CONFIGURED) {
    onState?.("running");
    mockIntegrations.sync(mock(), id);
    onState?.("succeeded");
    return;
  }
  await runJob(api, `/integrations/${encodeURIComponent(id)}/sync`, new FormData(), { onState });
}
