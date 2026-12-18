/** Map each source (alerts, in-app notifications, review queue, what changed) to one inbox item. Pure. */
import type { Alert } from "../alerts/types";
import { itemTitle } from "../review/logic";
import type { WhatChanged } from "../what-changed/types";
import type { ReviewItem } from "@/lib/types";
import type { Delivery } from "./logic";
import type { InboxItem, InboxTopic, Severity } from "./inbox-logic";

export interface Where { machine: string | null; lineId: string | null; lineName: string | null }
export const NO_WHERE: Where = { machine: null, lineId: null, lineName: null };

/** Words that make an item a safety item. A fixed rule on the item's own text; nothing here is a model's guess. */
const SAFETY_WORDS = /\b(safety|hazard|injur\w*|lock-?out|e-?stop|emergency stop|guard(ing)? (open|bypass\w*)|light curtain)\b/i;

export const severityOf = (text: string, base: Severity = "normal"): Severity => (SAFETY_WORDS.test(text) ? "safety" : base);

const alertTopic = (a: Alert): InboxTopic =>
  a.kind === "service_bulletin" ? "fault" : "part";

export function alertItem(a: Alert, where: Where = NO_WHERE): InboxItem {
  const href = a.kind === "service_bulletin" && a.machine_id && a.fault_code ? `/machines/${a.machine_id}/troubleshoot`
    : a.machine_id ? `/machines/${a.machine_id}` : a.storeroom_id ? "/spares" : "/alerts";
  const label = href.includes("/troubleshoot") ? "Open fix" : a.machine_id ? "Open machine" : a.storeroom_id ? "Open spares" : "Open alert";
  // A part with none left in the storeroom stops a repair, so it is critical; a bulletin about safety is a safety item.
  const severity = severityOf(`${a.title} ${a.body}`, a.kind === "spare_zero" ? "critical" : "normal");
  return { id: `alert:${a.id}`, type: "alert", topic: alertTopic(a), text: a.title, ...where, at: a.created_at, severity, action: { label, href } };
}

const DELIVERY_TOPIC: Record<string, InboxTopic> = { alert: "fault", my_work: "work", alert_digest: "part" };
/** Reports and digests tell me what happened; an alert or my own work asks something of me. */
const NEEDS_ME_DELIVERY = new Set(["alert", "my_work", "event"]);

function lineFromLink(link: string | null): string | null {
  const m = /^\/lines\/([^/?#]+)/.exec(link ?? "");
  return m ? decodeURIComponent(m[1]) : null;
}

export function deliveryItem(d: Delivery, lineName: (id: string) => string | null = () => null): InboxItem {
  const lineId = lineFromLink(d.link);
  return {
    id: `notification:${d.id}`, type: "notification", topic: DELIVERY_TOPIC[d.kind] ?? "summary", text: d.subject,
    machine: null, lineId, lineName: lineId ? lineName(lineId) : null, at: d.sent_at ?? d.created_at,
    severity: severityOf(d.subject, d.kind === "alert" ? "critical" : "normal"), fyi: !NEEDS_ME_DELIVERY.has(d.kind),
    action: { label: "Open report", href: d.link ?? "/alerts" },
  };
}

export function reviewItem(r: ReviewItem): InboxItem {
  return {
    id: `review:${r.id}`, type: "review", topic: "part", text: `Waiting for your review: ${itemTitle(r)}`,
    ...NO_WHERE, at: r.created_at ?? new Date(0).toISOString(), action: { label: "Review it", href: "/review" },
  };
}

/** The biggest changes on my line this week (the rule's own headlines, no rewording). */
export function changeItems(w: WhatChanged, limit = 2): InboxItem[] {
  return w.result.changes.slice(0, limit).map((c) => ({
    id: `change:${w.line_id}:${c.key}`, type: "change" as const, topic: "change" as const, text: c.headline,
    machine: c.machine, lineId: w.line_id, lineName: w.line, at: c.rise_at, fyi: true,
    action: { label: "See what changed", href: `/lines/${encodeURIComponent(w.line_id)}/shift` },
  }));
}
