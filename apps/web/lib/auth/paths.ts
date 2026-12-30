/** Pure routing helpers for auth (shared by proxy.ts, the login page and the callback route). */

export const DEFAULT_AFTER_LOGIN = "/plants";

/** Only same-site absolute paths survive; anything else (other origins, `//host`, `/\host`) goes home. */
export function safeNext(next: string | null | undefined): string {
  if (!next || !next.startsWith("/") || next.startsWith("//") || next.startsWith("/\\")) return DEFAULT_AFTER_LOGIN;
  return next;
}

const PUBLIC_PREFIXES = ["/login", "/auth/", "/hmi/", "/sw.js", "/manifest.webmanifest", "/it-review/", "/before-visit", "/embed/", "/screen/", "/tickets/board/", "/tickets/guest/", "/try", "/trust", "/unsubscribe", "/settings/case-studies/approve", "/admin/go-live/target"];  // /hmi/{machine}?t=token: view-only, token-checked by the API

const BARE_FOLDERS = ["/login", "/auth", "/invite", "/it-review", "/before-visit", "/screen", "/tickets/board", "/tickets/guest", "/trust", "/floor", "/oem", "/hmi", "/embed"];
/** Under a bare folder, but shown inside the app frame. */
const FRAMED = ["/hmi/setup", "/embed/setup", "/floor/labels"];

const under = (pathname: string, p: string) => pathname === p || pathname.startsWith(`${p}/`);

/** Brief 384: pages drawn without the app frame. None of the frame's data is asked for on them. */
export function isFramelessPath(pathname: string): boolean {
  if (pathname === "/hmi" || pathname === "/embed") return false;
  return !FRAMED.some((p) => under(pathname, p)) && BARE_FOLDERS.some((p) => under(pathname, p));
}

/** Paths reachable without a session. */
export function isPublicPath(pathname: string): boolean {
  if (pathname === "/favicon.ico") return true;
  if (pathname === "/hmi/setup" || pathname.startsWith("/hmi/setup/")) return false;
  if (pathname === "/embed/setup" || pathname.startsWith("/embed/setup/")) return false;  // embed token setup needs a login  // token setup needs a login
  return PUBLIC_PREFIXES.some((p) => (p.endsWith("/") ? pathname.startsWith(p) : pathname === p || pathname.startsWith(`${p}/`)));
}
