/**
 * Brief 231: the five sidebar sections under the pins. Pure and unit-tested. My area depends on the person's department
 * and level (223 org position), or on their role while they have none. A page `canOpen` refuses is not listed.
 */
import { type Me, type NavItem, type NavSection, type SidebarKey } from "../../components/shell/nav-items";
import type { Level } from "../org/types";
import type { Role } from "../roles/logic";
import type { CanOpen } from "./logic";
import { pageByKey } from "./pages";

export interface Who { role: Role | null; department: string | null; level: Level | null }

const ROLE_DEPARTMENT: Record<Role, string> = {
  manager: "plant_leadership", "line-owner": "production", maintenance: "maintenance", quality: "quality", controls: "controls",
};

/** The person's department: from their position, else the one their role stands for (the five old roles are aliases). */
export function departmentFor(role: Role | null, department: string | null | undefined): string {
  return department || ROLE_DEPARTMENT[role ?? "line-owner"];
}

/** My area: plant leadership → Plant; a manager or lead → My team, My department; production → My lines; maintenance → My machines. */
export function areaKeys({ role, department, level }: Who): string[] {
  const dept = departmentFor(role, department);
  const leads = level ? level !== "individual" : role === "manager";
  const keys: string[] = [];
  if (dept === "production") keys.push("my-lines");
  if (dept === "plant_leadership") keys.push("plant");
  if (leads) keys.push("team", "department");
  if (dept === "maintenance") keys.push("my-machines");
  return keys.length ? keys : ["department"];
}

const FIXED: { key: SidebarKey; label: string; icon: NavItem["icon"]; keys: string[] }[] = [
  { key: "me", label: "Me", icon: "home", keys: ["me", "my-work", "my-scorecard", "my-contribution", "goals", "my-alerts"] },
  { key: "area", label: "My area", icon: "plants", keys: [] },
  { key: "work", label: "Work", icon: "work", keys: ["tickets", "projects", "pm", "rounds", "changeovers", "department-queue"] },
  { key: "know", label: "Know", icon: "book", keys: ["book", "machines", "spares", "reports", "kpi-library"] },
  { key: "setup", label: "Setup", icon: "settings", keys: ["connect-data", "data-health", "org", "settings", "admin"] },
];

export type SidebarSection = NavSection<SidebarKey>;

export function buildSections(who: Who, { can, admin, me = {} }: { can: CanOpen; admin: boolean | null; me?: Me }): SidebarSection[] {
  // Setup is for admins and data roles (controls); an unknown admin flag (dev mode) locks nobody out.
  const setup = admin !== false || departmentFor(who.role, who.department) === "controls";
  return FIXED.filter((s) => s.key !== "setup" || setup).map((s) => ({
    key: s.key, label: s.label, icon: s.icon,
    items: (s.key === "area" ? areaKeys(who) : s.keys).filter(can).map((key) => {
      const item = pageByKey(key)!.item;
      return item.dynamic === "person" && me.userId ? { ...item, match: [`/people/${encodeURIComponent(me.userId)}`] } : item;
    }),
  })).filter((s) => s.items.length > 0);
}


