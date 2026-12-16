"use client";
/**
 * Brief 183: a page outside the person's role still opens (a link from the inbox, a shared link); a thin banner says
 * who usually uses it and offers the Role control. No 404 and no permission change: the API scopes decide what anyone
 * may do.
 */
import { usePathname } from "next/navigation";
import { usePersona } from "@/features/personas/persona-provider";
import { lineTabHidden, type RoleView } from "@/features/lines/tabs";
import { activeKey } from "@/features/sidebar-prefs/logic";
import { pageByKey } from "@/features/sidebar-prefs/pages";
import { ROLE_LABEL, ROLES, useRole } from "@/features/roles";
import { pageHiddenForRole, rolesForPath, type HomeRole } from "./nav-items";

const lineOf = (path: string) => /^\/lines\/([^/?#]+)/.exec(path)?.[1] ?? null;

/** Pages a role works with every day: never "somebody else's", whatever the group lists say. */
export const ROLE_OWN: Record<HomeRole, string[]> = {
  "line-owner": ["tickets", "projects", "book", "weekly-review"],
  maintenance: ["my-work", "tickets", "pm", "machines", "floor"],
  quality: ["tickets", "rounds", "book", "reports"],
  controls: ["tickets", "connect-data", "data-health", "what-changed"],
  manager: ["plant", "weekly-review", "projects", "tickets"],
};

/** The roles that have this page in their sidebar or line tabs (pure; unit-tested). */
export function rolesUsingPath(pathname: string): HomeRole[] {
  const lineId = lineOf(pathname);
  if (lineId) return ROLES.filter((r) => !lineTabHidden(pathname, decodeURIComponent(lineId), { role: r, admin: false }));
  return ROLES.filter((r) => rolesForPath(pathname).includes(r));
}

/** True when the page is outside this person's role (pure; unit-tested). */
export function outsideRole(pathname: string, view: RoleView): boolean {
  if (!view.role) return false;
  const own = ROLE_OWN[view.role].map((k) => pageByKey(k)!.item);
  if (activeKey(pathname, own)) return false;
  const lineId = lineOf(pathname);
  if (lineId) return lineTabHidden(pathname, decodeURIComponent(lineId), view) || pageHiddenForRole(pathname, view.role, view.admin);
  return pageHiddenForRole(pathname, view.role, view.admin);
}

export function RoleBanner() {
  const pathname = usePathname() ?? "/";
  const { role, setRole } = useRole();
  const { admin } = usePersona();
  if (!outsideRole(pathname, { role, admin })) return null;
  const users = rolesUsingPath(pathname);
  return (
    <div data-role-banner role="status" className="mb-4 flex flex-wrap items-center gap-x-3 gap-y-1 rounded-md border border-line bg-surface-sunken px-3 py-1.5 text-sm text-ink-muted">
      <span>This page is usually used by {users.length ? users.map((r) => ROLE_LABEL[r]).join(" or ") : "admins"}.</span>
      {users.length > 0 && (
        // Switches to the role that uses this page: the banner goes away and the sidebar changes (same Role as the sidebar control).
        <button type="button" onClick={() => setRole(users[0])}
          className="min-h-11 text-accent underline-offset-2 hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent md:min-h-0">Switch to {ROLE_LABEL[users[0]]}</button>
      )}
    </div>
  );
}
