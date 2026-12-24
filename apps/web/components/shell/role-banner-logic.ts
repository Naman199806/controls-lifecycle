/** The rules behind the role banner (brief 183), apart from the component so they are unit-tested. */
import { lineTabHidden, type RoleView } from "../../features/lines/tabs";
import { activeKey } from "../../features/sidebar-prefs/logic";
import { pageByKey } from "../../features/sidebar-prefs/pages";
import { ROLES } from "../../features/roles/logic";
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
