"use client";
/**
 * Brief 183: a page outside the person's role still opens (a link from the inbox, a shared link); a thin banner says
 * who usually uses it and offers the Role control. The company owner never sees it (brief 330). No 404 and no permission change: the API scopes decide what anyone
 * may do.
 */
import { usePathname } from "next/navigation";
import { usePersona } from "@/features/personas/persona-provider";
import { showsRoleBanner } from "@/features/personas/jobs";
import { useTenant } from "@/features/tenants/tenant-provider";
import { ROLE_LABEL, useRole } from "@/features/roles";
import { rolesUsingPath } from "./role-banner-logic";

export { outsideRole, ROLE_OWN, rolesUsingPath } from "./role-banner-logic";

export function RoleBanner() {
  const pathname = usePathname() ?? "/";
  const { role, setRole } = useRole();
  const { admin } = usePersona();
  const { active } = useTenant();
  if (!showsRoleBanner(pathname, { role, admin }, active?.role)) return null;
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
