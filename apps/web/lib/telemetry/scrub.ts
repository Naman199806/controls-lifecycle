/** Brief 279: scrub personal data and secrets from text before the browser reports an error.
 *  The API scrubs again (services/api/src/api/core/scrub.py); this is the first pass so nothing leaves the browser raw. */

export const REDACTED = "[redacted]";
const MAX_TEXT = 500;
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

const PATTERNS: Array<[RegExp, string]> = [
  [/\b([a-z][a-z0-9+.-]{1,20}):\/\/[^\s/@:]+(?::[^\s/@]*)?@/gi, `$1://${REDACTED}@`],
  [/\b(bearer|basic)\s+[A-Za-z0-9._~+/=-]{8,}/gi, `$1 ${REDACTED}`],
  [/\beyJ[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]*/g, REDACTED],
  [/\b([a-z0-9_.-]*(?:key|token|secret|passw(?:or)?d|pwd|authorization|cookie|session|dsn|credential|signature)[a-z0-9_.-]*)(\s*[=:]\s*)("[^"]*"|'[^']*'|[^\s,;&"'}]+)/gi, `$1$2${REDACTED}`],
  [/[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+/g, REDACTED],
  [/\b(?:sk|pk|rk|ghp|gho|xox[abp]|AKIA|AIza)[-_A-Za-z0-9]{12,}/g, REDACTED],
  [/\b(?:(?:25[0-5]|2[0-4]\d|1?\d?\d)\.){3}(?:25[0-5]|2[0-4]\d|1?\d?\d)\b/g, "[ip]"],
  [/(?<![\w.])(?:\+\d{1,3}[\s.-]?)?(?:\(\d{3}\)|\d{3})[\s.-]\d{3}[\s.-]\d{4}(?!\w)/g, "[phone]"],
  [/[\w .()-]+\.(?:csv|xlsx?|xlsm|l5x|l5k|acd|aml|zip|pdf|json|xml|txt|dwg|dxf)\b/gi, "[file]"],
  [/([A-Za-z]:[\\/]+Users[\\/]+)[^\\/\s]+/gi, "$1[user]"],
  [/(\/(?:home|Users)\/)[^/\s]+/g, "$1[user]"],
];
const URL_QUERY = /(https?:\/\/[^\s?#]+)\?[^\s#]*/g;
const OPAQUE = /\b[A-Za-z0-9_+=-]{32,}\b/g;

export function scrubText(input: unknown, limit = MAX_TEXT): string {
  let s = input == null ? "" : String(input);
  s = s.replace(URL_QUERY, "$1");
  for (const [re, to] of PATTERNS) s = s.replace(re, to);
  s = s.replace(OPAQUE, (m) => (UUID.test(m) ? m : REDACTED));
  s = s.replace(/\r/g, " ").replace(/\0/g, "");
  return s.length <= limit ? s : `${s.slice(0, limit)}…`;
}

/** A page path for a report: no query string, no fragment, ids folded so reports group (/lines/:id/hub). */
export function pathTemplate(path: unknown): string {
  const raw = String(path ?? "").split("#")[0].split("?")[0];
  const folded = raw.split("/").map((seg) => (UUID.test(seg) || /^\d+$/.test(seg) ? ":id" : seg)).join("/");
  return scrubText(folded || "/", 200);
}
