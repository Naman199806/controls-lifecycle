/** Pure helpers for the phone alerts screens (brief 129). Rules decide on the server; this only words and orders. */
import type { AlertEvent, AlertKind, AlertRule, AlertRuleBody } from "./types";

export const KIND_ORDER: AlertKind[] = ["line_down", "review_waiting", "unapproved_plc_change", "oee_below_target", "critical_spare_below_min"];

const UNIT_WORD: Record<string, string> = { minutes: "min", hours: "h", percent: "%", pieces: "" };

/** "Line down for 30 min or more" in plain words, from the rule as saved. */
export function ruleSentence(r: Pick<AlertRule, "kind" | "threshold" | "unit">): string {
  const n = r.threshold;
  const u = UNIT_WORD[r.unit] ?? r.unit;
  switch (r.kind) {
    case "line_down": return `Tell me when the line is down ${n ?? 30} ${u} or more`;
    case "oee_below_target": return `Tell me when a shift's OEE is below ${n ?? 65}${u}`;
    case "unapproved_plc_change": return `Tell me when a PLC change has no review after ${n ?? 1} ${u}`;
    case "review_waiting": return `Tell me when a review has waited ${n ?? 8} ${u} or more`;
    case "critical_spare_below_min": return "Tell me when a critical spare is below its minimum";
  }
}

export function hasThreshold(kind: AlertKind): boolean { return kind !== "critical_spare_below_min"; }

export function quietLabel(r: Pick<AlertRule, "quiet_start" | "quiet_end">): string {
  return r.quiet_start && r.quiet_end ? `Quiet ${r.quiet_start} to ${r.quiet_end}` : "No quiet hours";
}

/** The browser reports minutes behind UTC as a positive number; the server stores minutes ahead of UTC. */
export function offsetFromBrowser(date = new Date()): number { return -date.getTimezoneOffset(); }

export function validateRule(r: AlertRuleBody): string | null {
  if (hasThreshold(r.kind) && r.enabled && (r.threshold == null || !(r.threshold >= 0))) return "Enter a threshold (0 or more).";
  if ((r.quiet_start == null) !== (r.quiet_end == null)) return "Set both quiet hours times, or neither.";
  for (const t of [r.quiet_start, r.quiet_end]) if (t != null && !/^([01]\d|2[0-3]):[0-5]\d$/.test(t)) return "Quiet hours are HH:MM, 24 hour.";
  if (!(r.escalate_after_minutes >= 1 && r.escalate_after_minutes <= 1440)) return "Escalate after 1 to 1440 minutes.";
  if (!(r.daily_cap >= 1 && r.daily_cap <= 100)) return "Daily cap is 1 to 100.";
  return null;
}

export function toBody(r: AlertRule): AlertRuleBody {
  return { kind: r.kind, threshold: r.threshold, enabled: r.enabled, channel: r.channel, quiet_start: r.quiet_start,
    quiet_end: r.quiet_end, utc_offset_minutes: r.utc_offset_minutes, escalate_after_minutes: r.escalate_after_minutes,
    daily_cap: r.daily_cap, ...(r.area_id ? { area_id: r.area_id } : {}) };
}

/** Newest first, unacknowledged before acknowledged, escalations (you are the backup) first among open ones. */
export function sortInbox(items: AlertEvent[]): AlertEvent[] {
  return [...items].sort((a, b) => {
    const open = Number(a.acknowledged_at != null) - Number(b.acknowledged_at != null);
    if (open) return open;
    const esc = Number(b.escalated) - Number(a.escalated);
    if (esc && a.acknowledged_at == null) return esc;
    return b.created_at.localeCompare(a.created_at);
  });
}

export function ageLabel(iso: string, now: Date): string {
  const mins = Math.max(0, Math.round((now.getTime() - new Date(iso).getTime()) / 60000));
  if (mins < 1) return "just now";
  if (mins < 60) return `${mins} min ago`;
  const h = Math.floor(mins / 60);
  if (h < 48) return `${h} h ago`;
  return `${Math.floor(h / 24)} d ago`;
}

/** Web Push wants the VAPID public key as bytes. */
export function urlBase64ToBytes(b64: string): Uint8Array {
  const pad = "=".repeat((4 - (b64.length % 4)) % 4);
  const raw = atob((b64 + pad).replace(/-/g, "+").replace(/_/g, "/"));
  return Uint8Array.from(raw, (c) => c.charCodeAt(0));
}

/** Only same-app paths are followed from a push payload; anything else opens the inbox. */
export function safeLink(url: string | null | undefined): string {
  return url && /^\/[A-Za-z0-9/_\-?=&.%]*$/.test(url) && !url.startsWith("//") ? url : "/me/alerts";
}

export function pushSupport(g: { serviceWorker?: unknown; PushManager?: unknown; Notification?: unknown }): boolean {
  return Boolean(g.serviceWorker && g.PushManager && g.Notification);
}
