/** Brief 268: when the session ends mid-task, go to sign-in and come back to the same page. Drafts are already in local storage. */
import { safeNext } from "./paths";

/** `/login?next=<where you were>`; never loops from the login page itself. */
export function loginUrlFor(pathname: string, search = ""): string {
  if (pathname === "/login" || pathname.startsWith("/login/")) return "/login";
  return `/login?next=${encodeURIComponent(safeNext(`${pathname}${search}`))}`;
}
