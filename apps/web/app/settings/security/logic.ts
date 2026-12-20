/** Pure helpers for the security page (brief 111). Mirrors the server rules so the form explains itself early;
 *  the API and database decide (store.tenant_admin.normalize_domain, deletion_request_guard). */
import type { DeletionRequest, TenantExport } from "./types";

const DOMAIN = /^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)+$/;
/** Consumer mail domains cannot be claimed for single sign-on (same list as the server). */
export const PUBLIC_MAIL_DOMAINS = new Set([
  "gmail.com", "googlemail.com", "outlook.com", "hotmail.com", "live.com", "msn.com", "yahoo.com", "icloud.com",
  "me.com", "aol.com", "proton.me", "protonmail.com", "gmx.com", "gmx.de", "web.de", "yandex.com", "mail.com",
  "qq.com", "163.com",
]);

export function normalizeDomain(raw: string): string {
  return raw.trim().toLowerCase().replace(/^@/, "").replace(/\.$/, "");
}

/** null when the domain is acceptable, else a sentence for the form. */
export function domainError(raw: string): string | null {
  const d = normalizeDomain(raw);
  if (!d) return "Enter your company email domain, for example plant.example.com.";
  if (d.length > 253 || !DOMAIN.test(d)) return "That does not look like a domain. Use the part after @ in your work email.";
  if (PUBLIC_MAIL_DOMAINS.has(d)) return "A public mail domain cannot be used for single sign-on.";
  return null;
}

export function emailDomain(email: string | null | undefined): string | null {
  const at = (email ?? "").lastIndexOf("@");
  return at > 0 ? normalizeDomain((email ?? "").slice(at + 1)) || null : null;
}

/** Why "SSO required" cannot be switched on from this session, or null when it can (the API checks again). */
export function enforceBlocker(sessionSso: boolean, sessionEmail: string | null | undefined, domain: string,
                               providerName: string): string | null {
  const d = normalizeDomain(domain);
  if (sessionSso && emailDomain(sessionEmail) === d) return null;
  return `Sign in with ${providerName} using an @${d || "your-domain"} address first, so nobody gets locked out.`;
}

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

const ISO_DAY = /^\d{4}-\d{2}-\d{2}$/;
export function rangeError(since: string, until: string): string | null {
  if (!ISO_DAY.test(since) || !ISO_DAY.test(until)) return "Pick a start and an end date.";
  if (since > until) return "The start date is after the end date.";
  return null;
}

export function isoDay(d: Date): string {
  return d.toISOString().slice(0, 10);
}

// ---- data retention (brief 293) ----------------------------------------------------------------------
export const RETENTION_LIMITS = { raw: [1, 60], minute: [30, 800], hour: [395, 3650] } as const;

/** One plain sentence per field that is out of range, empty when the three values can be saved. */
export function retentionErrors(raw: number, minute: number, hour: number | null): string[] {
  const out: string[] = [];
  const [r0, r1] = RETENTION_LIMITS.raw, [m0, m1] = RETENTION_LIMITS.minute, [h0, h1] = RETENTION_LIMITS.hour;
  if (!Number.isInteger(raw) || raw < r0 || raw > r1) out.push(`Raw readings are kept for ${r0} to ${r1} days.`);
  if (!Number.isInteger(minute) || minute < m0 || minute > m1) out.push(`Per-minute values are kept for ${m0} to ${m1} days.`);
  if (hour !== null && (!Number.isInteger(hour) || hour < h0 || hour > h1)) out.push(`Per-hour values are kept for ${h0} to ${h1} days, or for good.`);
  return out;
}
