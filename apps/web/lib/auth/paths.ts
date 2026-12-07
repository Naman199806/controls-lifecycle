/** Pure routing helpers for auth (shared by proxy.ts, the login page and the callback route). */

export const DEFAULT_AFTER_LOGIN = "/plants";

/** Only same-site absolute paths survive; anything else (other origins, `//host`, `/\host`) goes home. */
export function safeNext(next: string | null | undefined): string {
  if (!next || !next.startsWith("/") || next.startsWith("//") || next.startsWith("/\\")) return DEFAULT_AFTER_LOGIN;
  return next;
}

const PUBLIC_PREFIXES = ["/login", "/auth/"];

/** Paths reachable without a session. */
export function isPublicPath(pathname: string): boolean {
  if (pathname === "/favicon.ico") return true;
  return PUBLIC_PREFIXES.some((p) => (p.endsWith("/") ? pathname.startsWith(p) : pathname === p || pathname.startsWith(`${p}/`)));
}
