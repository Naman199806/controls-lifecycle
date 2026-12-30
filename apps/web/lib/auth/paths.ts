/** Pure routing helpers for auth (shared by proxy.ts, the login page and the callback route). */

export const DEFAULT_AFTER_LOGIN = "/plants";

/** Only same-site absolute paths survive; anything else (other origins, `//host`, `/\host`) goes home. */
export function safeNext(next: string | null | undefined): string {
  if (!next || !next.startsWith("/") || next.startsWith("//") || next.startsWith("/\\")) return DEFAULT_AFTER_LOGIN;
  return next;
}

const PUBLIC_PREFIXES = ["/login", "/auth/", "/hmi/", "/sw.js", "/manifest.webmanifest", "/it-review/", "/before-visit", "/embed/", "/screen/", "/tickets/board/", "/tickets/guest/", "/try", "/trust", "/unsubscribe", "/settings/case-studies/approve", "/admin/go-live/target"];  // /hmi/{machine}?t=token: view-only, token-checked by the API

/** Paths reachable without a session. */
export function isPublicPath(pathname: string): boolean {
  if (pathname === "/favicon.ico") return true;
  if (pathname === "/hmi/setup" || pathname.startsWith("/hmi/setup/")) return false;
  if (pathname === "/embed/setup" || pathname.startsWith("/embed/setup/")) return false;  // embed token setup needs a login  // token setup needs a login
  return PUBLIC_PREFIXES.some((p) => (p.endsWith("/") ? pathname.startsWith(p) : pathname === p || pathname.startsWith(`${p}/`)));
}
