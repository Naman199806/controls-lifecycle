/** Shapes of the /v1 webhook routes (docs/api/v1.openapi.json). Additive only, like the API. */
export type EventType = "stop.started" | "stop.ended" | "oee.shift_closed" | "alert.raised" | "work_order.changed" | "handover.signed";

export type Webhook = { id: string; url: string; events: string[]; description: string; active: boolean; created_at: string };
export type WebhookIn = { url: string; events: string[]; description: string };
export type WebhookCreated = { webhook: Webhook; secret: string };

export type DeliveryAttempt = { at: string; attempt: number; ok: boolean; status: number | null; error: string | null };
export type Delivery = {
  id: string; webhook_id: string; event_id: string; event_type: string | null;
  status: "pending" | "delivered" | "failed"; attempts: number; next_attempt_at: string | null;
  last_status: number | null; last_error: string | null; created_at: string; delivered_at: string | null; log: DeliveryAttempt[];
};
export type EventInfo = { type: string; description: string };
