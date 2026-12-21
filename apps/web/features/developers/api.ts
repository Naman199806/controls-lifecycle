/** Developers page services: webhook subscriptions and the delivery log (admin, signed-in member). Offline they run on a mock. */
import { api, API_CONFIGURED } from "@/lib/api";
import { fetchAll } from "@/lib/api/paginate";
import { mockWebhooks, seedWebhooks, type MockDb } from "./mock-webhooks";
import type { Delivery, Webhook, WebhookCreated, WebhookIn } from "./types";

let db: MockDb | null = null;
const mock = () => (db ??= seedWebhooks());

export async function listWebhooks(): Promise<Webhook[]> {
  if (!API_CONFIGURED) return mockWebhooks.list(mock()).map((h) => ({ ...h }));
  return fetchAll<Webhook>(api.get, "/v1/webhooks");
}

export async function createWebhook(body: WebhookIn): Promise<WebhookCreated> {
  if (!API_CONFIGURED) return mockWebhooks.create(mock(), body);
  return api.post<WebhookCreated>("/v1/webhooks", { body });
}

export async function setWebhookActive(id: string, active: boolean): Promise<Webhook> {
  if (!API_CONFIGURED) return { ...mockWebhooks.setActive(mock(), id, active) };
  return api.patch<Webhook>(`/v1/webhooks/${encodeURIComponent(id)}`, { body: { active } });
}

export async function deleteWebhook(id: string): Promise<void> {
  if (!API_CONFIGURED) return mockWebhooks.remove(mock(), id);
  await api.delete(`/v1/webhooks/${encodeURIComponent(id)}`);
}

export async function listDeliveries(): Promise<Delivery[]> {
  if (!API_CONFIGURED) return mockWebhooks.deliveries(mock()).map((d) => ({ ...d }));
  const page = await api.get<{ items: Delivery[] }>("/v1/webhooks/deliveries", { query: { limit: 100 } });
  return page.items;
}

export async function replayDelivery(id: string): Promise<Delivery> {
  if (!API_CONFIGURED) return { ...mockWebhooks.replay(mock(), id) };
  return api.post<Delivery>(`/v1/webhooks/deliveries/${encodeURIComponent(id)}/replay`);
}
