/** Pure helpers for the report schedules screens. Numbers are written by the one formatter (metric-source/format). */
import { formatMetric } from "../metric-source/format";
import type { Channel, NewSubscription, PackCell, PackInfo, PackKey, Send, SendStatus, SubStatus, Subscription } from "./types";

export const WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"] as const;
export const CHANNEL_LABEL: Record<Channel, string> = { email: "Email (PDF attached)", teams: "Microsoft Teams", slack: "Slack" };
export const CHANNEL_SHORT: Record<Channel, string> = { email: "Email", teams: "Teams", slack: "Slack" };
export const SUB_LABEL: Record<SubStatus, string> = { active: "On", paused: "Paused", unsubscribed: "Unsubscribed" };
export const SEND_LABEL: Record<SendStatus, string> = { pending: "Waiting to send", sent: "Delivered", failed: "Failed" };

export function whenText(pack: Pick<PackInfo, "cadence">, f: { weekday: number | null; month_day: number | null; time: string; tz: string }): string {
  if (pack.cadence === "monthly") return `Day ${f.month_day ?? 1} of each month at ${f.time} (${f.tz})`;
  return `Every ${WEEKDAYS[f.weekday ?? 0]} at ${f.time} (${f.tz})`;
}

/** The body of a subscribe request from the form's strings. A weekly pack sends a weekday, a monthly one a day of the month. */
export function toSubscription(pack: PackInfo, v: { channel: string; weekday: string; month_day: string; time: string; tz: string }): NewSubscription {
  return {
    pack_key: pack.key, channel: v.channel as Channel, time: v.time, tz: v.tz,
    ...(pack.cadence === "monthly" ? { month_day: Number(v.month_day) } : { weekday: Number(v.weekday) }),
  };
}

export const isTime = (v: string) => /^([01]\d|2[0-3]):[0-5]\d$/.test(v);

export function timeZones(current: string): string[] {
  let zones: string[] = [];
  try { zones = (Intl as unknown as { supportedValuesOf?: (k: string) => string[] }).supportedValuesOf?.("timeZone") ?? []; } catch { zones = []; }
  const base = zones.length ? zones : ["UTC", "America/New_York", "America/Chicago", "America/Denver", "America/Los_Angeles", "Europe/London", "Europe/Berlin", "Asia/Tokyo", "Australia/Sydney"];
  return base.includes(current) ? base : [current, ...base];
}

/** "OEE: 71% (goal 85%)": the same sentence the email carries. */
export function cellText(c: PackCell): string {
  let out = `${c.label}: ${c.display}`;
  if (c.goal_display) out += ` (goal ${c.goal_display})`;
  if (c.normal_display) out += ` (normal ${c.normal_display})`;
  if (c.status === "partial") out += " [partial data]";
  return out;
}

/** The string the page would show for a cell: raw value and unit through the one formatter. Equal to ``c.display``. */
export const shown = (c: PackCell): string => formatMetric(c.value, c.unit);

export const canRetry = (s: Pick<Send, "status">) => s.status === "failed";
export const sendTone = (s: SendStatus): "success" | "danger" | "neutral" => (s === "sent" ? "success" : s === "failed" ? "danger" : "neutral");

/** Subscriptions a person has, per pack, for the "you are not subscribed" hint. */
export function subscribedKeys(subs: Subscription[]): Set<PackKey> {
  return new Set(subs.filter((s) => s.status === "active").map((s) => s.pack_key));
}

/** Teams and Slack post into the plant's channel: everyone in it sees the report. Said before someone picks them. */
export const channelWarning = (c: Channel): string | null =>
  c === "email" ? null : `${CHANNEL_SHORT[c]} posts to the plant's channel, so everyone in that channel sees this report. Choose email to keep it private.`;
