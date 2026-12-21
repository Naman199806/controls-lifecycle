/** Pure helpers for the security page (brief 111). Mirrors the server rules so the form explains itself early;
 *  the API and database decide (store.tenant_admin.normalize_domain, deletion_request_guard). */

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

const ISO_DAY = /^\d{4}-\d{2}-\d{2}$/;
export function rangeError(since: string, until: string): string | null {
  if (!ISO_DAY.test(since) || !ISO_DAY.test(until)) return "Pick a start and an end date.";
  if (since > until) return "The start date is after the end date.";
  return null;
}

export function isoDay(d: Date): string {
  return d.toISOString().slice(0, 10);
}
