/** Offline webhooks (no API configured). The secret exists only in the create response, as with the API. */
import { ApiError } from "../../lib/api/client";
import { EVENTS, validateWebhook } from "./logic";
import type { Delivery, Webhook, WebhookCreated, WebhookIn } from "./types";

export type MockDb = { hooks: Webhook[]; deliveries: Delivery[]; seq: number };

export function seedWebhooks(): MockDb {
  const now = Date.now();
  const iso = (m: number) => new Date(now - m * 60000).toISOString();
  const hook: Webhook = { id: "0193c000-0000-7000-8000-00000000w001", url: "https://bi.example.com/racklore-hook", events: ["stop.ended", "oee.shift_closed"], description: "Sample: BI tool", active: true, created_at: iso(3000) };
  const mk = (n: number, type: string, status: Delivery["status"], attempts: number, minAgo: number, code: number | null): Delivery => ({
    id: `0193c000-0000-7000-8000-00000000d${String(n).padStart(3, "0")}`, webhook_id: hook.id, event_id: `0193c000-0000-7000-8000-00000000e${String(n).padStart(3, "0")}`, event_type: type,
    status, attempts, next_attempt_at: status === "pending" ? iso(-5) : null, last_status: code, last_error: code && code >= 400 ? `HTTP ${code}` : null, created_at: iso(minAgo),
    delivered_at: status === "delivered" ? iso(minAgo - 1) : null, log: Array.from({ length: attempts }, (_, i) => ({ at: iso(minAgo - i), attempt: i + 1, ok: status === "delivered" && i === attempts - 1, status: code, error: null })),
  });
  return { seq: 1, hooks: [hook], deliveries: [mk(1, "stop.ended", "delivered", 1, 20, 200), mk(2, "oee.shift_closed", "delivered", 2, 140, 200), mk(3, "stop.ended", "failed", 6, 600, 503)] };
}

export const mockWebhooks = {
  list: (db: MockDb) => db.hooks,
  create(db: MockDb, body: WebhookIn): WebhookCreated {
    const bad = validateWebhook(body.url, body.events, body.description, true);
    if (bad) throw new ApiError("REQUEST_INVALID", bad, 422, null);
    const unknown = body.events.filter((e) => !EVENTS.some((x) => x.type === e));
    if (unknown.length) throw new ApiError("STORE_INVALID_INPUT", `unknown event type: ${unknown.join(", ")}`, 422, null);
    const n = ++db.seq;
    const webhook: Webhook = { id: `0193c000-0000-7000-8000-00000000w${String(n).padStart(3, "0")}`, url: body.url.trim(), events: [...new Set(body.events)].sort(), description: body.description.trim(), active: true, created_at: new Date().toISOString() };
    db.hooks.push(webhook);
    return { webhook, secret: `whsec_${Array.from({ length: 40 }, () => "abcdefghijklmnopqrstuvwxyz0123456789"[Math.floor(Math.random() * 36)]).join("")}` };
  },
  setActive(db: MockDb, id: string, active: boolean): Webhook {
    const h = db.hooks.find((x) => x.id === id);
    if (!h) throw new ApiError("NOT_FOUND", "Not found", 404, null);
    h.active = active;
    return h;
  },
  remove(db: MockDb, id: string): void {
    if (!db.hooks.some((x) => x.id === id)) throw new ApiError("NOT_FOUND", "Not found", 404, null);
    db.hooks = db.hooks.filter((x) => x.id !== id);
    db.deliveries = db.deliveries.filter((d) => d.webhook_id !== id);
  },
  deliveries: (db: MockDb) => db.deliveries,
  replay(db: MockDb, id: string): Delivery {
    const d = db.deliveries.find((x) => x.id === id);
    if (!d) throw new ApiError("NOT_FOUND", "Not found", 404, null);
    d.status = "delivered"; d.attempts += 1; d.last_status = 200; d.last_error = null; d.delivered_at = new Date().toISOString();
    return d;
  },
};
