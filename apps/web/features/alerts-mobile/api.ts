/** Line owner on the phone (brief 129) services. Read-only toward plant systems: alerts read facts, approvals go through
 *  the Line Hub review endpoint. Offline (no API configured) they run on the in-memory mock in ./mock. */
import { api, API_CONFIGURED } from "@/lib/api";
import { mockPause } from "@/lib/api/mock-latency";
import { review } from "@/features/line-hub/api";
import * as M from "./mock";
import type { AlertEvent, AlertPage, AlertRuleBody, AlertRules, ReviewDecision } from "./types";

const enc = encodeURIComponent;
const pause = (ms = 150) => new Promise((r) => setTimeout(r, ms));

export async function listAlerts(openOnly = false): Promise<AlertPage> {
  if (!API_CONFIGURED) {
    await pause();
    const items = M.mockEvents().filter((e) => !openOnly || !e.acknowledged_at);
    return { items, next_cursor: null, unread: M.mockEvents().filter((e) => !e.acknowledged_at).length };
  }
  return api.get<AlertPage>("/me/alerts", { query: { open_only: openOnly || undefined, limit: 50 } });
}

export async function ackAlert(id: string): Promise<AlertEvent> {
  if (!API_CONFIGURED) { await mockPause("alert.ack"); return M.mockAck(id); }
  return api.post<AlertEvent>(`/me/alerts/${enc(id)}/ack`);
}

export async function resolveAlert(id: string): Promise<AlertEvent> {
  if (!API_CONFIGURED) { await mockPause("alert.resolve"); return M.mockResolve(id); }
  return api.post<AlertEvent>(`/me/alerts/${enc(id)}/resolve`);
}

/** Approve or ask for changes on the review an alert points at: the brief 121 endpoint, and the alert is acknowledged. */
export async function decideReview(e: AlertEvent, decision: ReviewDecision, comment: string | null): Promise<string> {
  if (!e.change_request_id) throw new Error("This alert is not about a review");
  if (!API_CONFIGURED) { await pause(); await ackAlert(e.id); return M.mockReview(e.change_request_id, decision); }
  const cr = await review(e.change_request_id, decision, comment);
  await ackAlert(e.id);
  return cr.status;
}

export async function getAlertRules(lineId: string): Promise<AlertRules> {
  if (!API_CONFIGURED) { await pause(); return M.mockRules(lineId); }
  return api.get<AlertRules>(`/lines/${enc(lineId)}/alert-rules`);
}

export async function saveAlertRules(lineId: string, rules: AlertRuleBody[]): Promise<AlertRules> {
  if (!API_CONFIGURED) { await pause(); return M.mockSaveRules(lineId, rules); }
  return api.put<AlertRules>(`/lines/${enc(lineId)}/alert-rules`, { body: { rules } });
}

export async function addPushSubscription(sub: { endpoint: string; p256dh: string; auth: string; user_agent?: string }): Promise<void> {
  if (!API_CONFIGURED) { await pause(); return; }
  await api.post(`/me/push-subscriptions`, { body: sub });
}

export async function removePushSubscription(endpoint: string): Promise<void> {
  if (!API_CONFIGURED) { await pause(); return; }
  await api.delete(`/me/push-subscriptions`, { body: { endpoint } });
}
