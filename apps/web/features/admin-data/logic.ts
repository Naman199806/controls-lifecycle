/** Pure helpers for export, two-person deletion and retention (briefs 111, 293, 303). The API and database decide. */
import type { DeletionRequest, TenantExport } from "./types";

/** "6 days 4 hours" until a deletion runs; "due now" once the hold is over. */
export function holdLeft(holdUntil: string, now: Date = new Date()): string {
  const ms = new Date(holdUntil).getTime() - now.getTime();
  if (!(ms > 0)) return "due now";
  const h = Math.floor(ms / 3_600_000);
  const d = Math.floor(h / 24);
  const rest = h % 24;
  if (d === 0) return rest <= 0 ? "less than an hour" : `${rest} hour${rest === 1 ? "" : "s"}`;
  return `${d} day${d === 1 ? "" : "s"}${rest ? ` ${rest} hour${rest === 1 ? "" : "s"}` : ""}`;
}

export function pendingDeletion(items: DeletionRequest[]): DeletionRequest | null {
  return items.find((d) => d.status === "pending") ?? null;
}

/** Where a pending deletion stands for the person looking at it. */
export function deletionStage(d: DeletionRequest): "you-wait" | "you-approve" | "approved" {
  if (d.approved_at) return "approved";
  return d.you_requested ? "you-wait" : "you-approve";
}

/** The export's state in plain words, for the list. */
export function exportState(e: TenantExport): { label: string; tone: "success" | "neutral" | "danger" | "info" } {
  if (e.status === "failed") return { label: "Failed", tone: "danger" };
  if (e.status === "pending") return { label: "Preparing", tone: "info" };
  if (e.expired || !e.download_url) return { label: "Link expired", tone: "neutral" };
  return { label: "Ready", tone: "success" };
}

export function fmtBytes(n: number | null | undefined): string {
  if (n == null) return "–";
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  return `${(n / 1024 / 1024).toFixed(1)} MB`;
}

/** The signed link is relative to the API: make it absolute for a plain browser download. */
export function absoluteLink(path: string, apiBase: string | undefined): string {
  if (/^https?:\/\//.test(path)) return path;
  return `${(apiBase ?? "").replace(/\/$/, "")}${path}`;
}

export const RETENTION_LIMITS = {
  raw: [1, 60], minute: [30, 800], hour: [395, 3650], audit: [365, 36500], photo: [30, 3650],
} as const;

const outside = (v: number, [lo, hi]: readonly [number, number]) => !Number.isInteger(v) || v < lo || v > hi;

/** One plain sentence per field that is out of range, empty when the three reading values can be saved. */
export function retentionErrors(raw: number, minute: number, hour: number | null): string[] {
  const out: string[] = [];
  const { raw: r, minute: m, hour: h } = RETENTION_LIMITS;
  if (outside(raw, r)) out.push(`Raw readings are kept for ${r[0]} to ${r[1]} days.`);
  if (outside(minute, m)) out.push(`Per-minute values are kept for ${m[0]} to ${m[1]} days.`);
  if (hour !== null && outside(hour, h)) out.push(`Per-hour values are kept for ${h[0]} to ${h[1]} days, or for good.`);
  return out;
}

/** The same for the audit log and photos. */
export function recordRetentionErrors(audit: number, photo: number | null): string[] {
  const out: string[] = [];
  const { audit: a, photo: p } = RETENTION_LIMITS;
  if (outside(audit, a)) out.push(`The audit log is kept for ${a[0]} days (one year) or more.`);
  if (photo !== null && outside(photo, p)) out.push(`Photos are kept for ${p[0]} to ${p[1]} days, or for good.`);
  return out;
}

/** What applies when a company has changed nothing: shown to visitors of the trust page. */
export const DEFAULT_RETENTION = [
  { data: "Raw readings", kept: "30 days", detail: "Every tag value as it was read." },
  { data: "Per-minute values", kept: "395 days", detail: "Count, average, minimum and maximum per tag." },
  { data: "Per-hour values", kept: "kept", detail: "The same figures per hour, for long trends." },
  { data: "Photos", kept: "kept", detail: "Until you set a limit, delete them or leave." },
  { data: "Audit log", kept: "2555 days (about 7 years)", detail: "Never less than one year." },
];
