/** Pure helpers for the alerts screen (unit-tested in logic.test.ts). */
import type { BulletinAlert } from "../troubleshoot/fixes-types";
import type { Alert, AlertFilter, AlertKind } from "./types";

export const KIND_LABEL: Record<AlertKind, string> = {
  lifecycle_change: "Lifecycle change",
  spare_zero: "Spare at zero",
  risk_threshold: "Risk threshold",
  service_bulletin: "Service bulletin",
};

/** Badge tone per kind. Bulletins are OEM notices (info), not a rule verdict about the part. */
export function kindTone(k: AlertKind): "neutral" | "danger" | "info" {
  if (k === "risk_threshold") return "neutral";
  if (k === "service_bulletin") return "info";
  return "danger";
}

export const FILTERS: { value: AlertFilter; label: string }[] = [
  { value: "all", label: "All alerts" },
  { value: "unread", label: "Unread" },
  { value: "lifecycle_change", label: "Lifecycle changes" },
  { value: "spare_zero", label: "Spares at zero" },
  { value: "risk_threshold", label: "Risk threshold" },
  { value: "service_bulletin", label: "Service bulletins" },
];

// ---- service bulletins (brief 108): GET /bulletin-alerts mapped into the inbox ----

const BULLETIN_PREFIX = "bulletin:";

export const isBulletinAlert = (id: string) => id.startsWith(BULLETIN_PREFIX);
export const bulletinMatchId = (id: string) => id.slice(BULLETIN_PREFIX.length);

/** Inbox ids vs bulletin match ids (read on a bulletin = acknowledge it). */
export function splitIds(ids: string[]): { inbox: string[]; bulletins: string[] } {
  return { inbox: ids.filter((i) => !isBulletinAlert(i)), bulletins: ids.filter(isBulletinAlert).map(bulletinMatchId) };
}

const BULLETIN_SOURCE: Record<BulletinAlert["bulletin"]["source"], (oem: string) => string> = {
  oem: (oem) => `Published by ${oem}`,
  import: () => "Imported bulletin",
  manual: () => "Added by your team",
};

/** One bulletin match as an inbox alert. Open (not yet acknowledged or dismissed) reads as unread. */
export function bulletinAlert(m: BulletinAlert): Alert {
  const b = m.bulletin;
  const what = [b.oem, b.model].filter(Boolean).join(" ");
  const body = [`${m.machine_name}: ${what} bulletin "${b.title}".`, b.summary, b.action].filter(Boolean).join(" ");
  return {
    id: BULLETIN_PREFIX + m.id, kind: "service_bulletin", title: m.alert_text, body,
    old_value: null, new_value: b.severity, catalog_number: m.catalog_number, device_id: m.device_id,
    machine_id: m.machine_id, storeroom_id: null, source_url: b.url, source_note: BULLETIN_SOURCE[b.source](b.oem),
    created_at: m.created_at, read: m.status !== "open", fault_code: b.fault_codes[0] ?? null,
  };
}

/** Inbox alerts and bulletin alerts in one list, newest first. */
export function mergeAlerts(inbox: Alert[], bulletins: Alert[]): Alert[] {
  return [...inbox, ...bulletins].sort((a, b) => (a.created_at < b.created_at ? 1 : a.created_at > b.created_at ? -1 : 0));
}

/** Query for GET /alerts from a filter choice. */
export function filterQuery(f: AlertFilter): { unread_only?: boolean; kind?: AlertKind } {
  if (f === "all" || f === "service_bulletin") return {};   // bulletins come from /bulletin-alerts
  if (f === "unread") return { unread_only: true };
  return { kind: f };
}

export function applyFilter(items: Alert[], f: AlertFilter): Alert[] {
  if (f === "all") return items;
  if (f === "unread") return items.filter((a) => !a.read);
  return items.filter((a) => a.kind === f);
}

export type TrustTone = "neutral" | "info" | "accent";

/**
 * How the alert is backed, in the design system's trust language. Lifecycle alerts come from
 * confirmed catalog records (with the source link); risk alerts are rules-engine output ("Rule
 * verdict" + weights version); spare alerts come from the storeroom import. None of them is AI.
 */
export function trustLabel(a: Pick<Alert, "kind" | "source_url" | "source_note">): { label: string; detail: string; tone: TrustTone } {
  if (a.kind === "lifecycle_change") {
    return { label: "Confirmed record", detail: a.source_url ? hostOf(a.source_url) : "Source missing", tone: "info" };
  }
  if (a.kind === "service_bulletin") {
    return { label: a.source_note ?? "Service bulletin", detail: a.source_url ? hostOf(a.source_url) : "No link on file", tone: "info" };
  }
  if (a.kind === "risk_threshold") {
    const version = /risk weights\s+(\S+)/i.exec(a.source_note ?? "")?.[1];
    return { label: "Rule verdict", detail: version ? `Risk weights ${version}` : "Risk weights", tone: "neutral" };
  }
  return { label: "Storeroom import", detail: "Quantity on the shelf", tone: "neutral" };
}

export function hostOf(url: string): string {
  try {
    return new URL(url).host.replace(/^www\./, "");
  } catch {
    return url;
  }
}

/** Where "Open" goes: the device page when there is one, else the machine. Storeroom alerts have none. */
export function alertHref(a: Pick<Alert, "device_id" | "machine_id"> & Partial<Pick<Alert, "kind" | "fault_code">>): string | null {
  // A bulletin opens the machine's troubleshoot page for the fault it fixes (the fixes panel shows the bulletin).
  if (a.kind === "service_bulletin" && a.machine_id) {
    const m = `/machines/${encodeURIComponent(a.machine_id)}`;
    return a.fault_code ? `${m}/troubleshoot?fault=${encodeURIComponent(a.fault_code)}` : m;
  }
  if (a.device_id) return `/devices/${encodeURIComponent(a.device_id)}`;
  if (a.machine_id) return `/machines/${encodeURIComponent(a.machine_id)}`;
  return null;
}

/** Lifecycle values from the API mapped to StatusPill keys (unknown stays unknown, never "safe"). */
export function lifecycleValue(v: string | null): string | null {
  return v && ["active", "active_mature", "end_of_life", "discontinued", "unknown"].includes(v) ? v : null;
}

export interface AlertCounts { unread: number; lifecycle: number; spares: number; risk: number; bulletins: number }

export function countAlerts(items: Alert[], unread?: number): AlertCounts {
  return {
    unread: unread ?? items.filter((a) => !a.read).length,
    lifecycle: items.filter((a) => a.kind === "lifecycle_change").length,
    spares: items.filter((a) => a.kind === "spare_zero").length,
    risk: items.filter((a) => a.kind === "risk_threshold").length,
    bulletins: items.filter((a) => a.kind === "service_bulletin").length,
  };
}

/** "Today", "Yesterday", or a short date: groups the list by the day an alert was raised (UTC). */
export function dayLabel(iso: string, now: Date = new Date()): string {
  const d = new Date(iso);
  const day = (x: Date) => Date.UTC(x.getUTCFullYear(), x.getUTCMonth(), x.getUTCDate());
  const diff = Math.round((day(now) - day(d)) / 86_400_000);
  if (diff === 0) return "Today";
  if (diff === 1) return "Yesterday";
  return d.toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" });
}

export function groupByDay(items: Alert[], now: Date = new Date()): { day: string; items: Alert[] }[] {
  const out: { day: string; items: Alert[] }[] = [];
  for (const a of items) {
    const day = dayLabel(a.created_at, now);
    const last = out[out.length - 1];
    if (last && last.day === day) last.items.push(a);
    else out.push({ day, items: [a] });
  }
  return out;
}

export function timeOf(iso: string): string {
  return new Date(iso).toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit", timeZone: "UTC" }) + " UTC";
}

/** Apply a read mark locally so the list and badge update without a refetch. */
export function markLocally(items: Alert[], ids: string[] | "all"): Alert[] {
  const set = ids === "all" ? null : new Set(ids);
  return items.map((a) => (set === null || set.has(a.id) ? { ...a, read: true } : a));
}

export function badgeText(unread: number): string | null {
  if (unread <= 0) return null;
  return unread > 99 ? "99+" : String(unread);
}

export function digestSummary(optOut: boolean): string {
  return optOut
    ? "You will not get the weekly email. Alerts still show here."
    : "Once a week you get one email with the past week's alerts and their sources.";
}
