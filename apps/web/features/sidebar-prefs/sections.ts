/**
 * Briefs 231 and 246: the sidebar sections under the pins. Pure and unit-tested. Me is everyone's. The department's own
 * section is exactly its row in docs/departments.md (the table lives in `rules/access.py` and reaches the web through
 * `features/access/matrix.json`); leads and managers add My team and My department, admins add Setup. Any other page a
 * person may open is reachable by search or a pin. A page `canOpen` refuses is not listed.
 */
import { type Me, type NavSection, type SidebarKey } from "../../components/shell/nav-items";
import type { Level } from "../org/types";
import type { Role } from "../roles/logic";
import type { CanOpen } from "./logic";
import matrix from "../access/matrix.json" with { type: "json" };
import { pageByKey } from "./pages";

export interface Who { role: Role | null; department: string | null; level: Level | null }

const ROLE_DEPARTMENT: Record<Role, string> = {
  manager: "plant_leadership", "line-owner": "production", maintenance: "maintenance", quality: "quality", controls: "controls",
};

/** The person's department: from their position, else the one their role stands for (the five old roles are aliases). */
export function departmentFor(role: Role | null, department: string | null | undefined): string {
  return department || ROLE_DEPARTMENT[role ?? "line-owner"];
}

const DEPARTMENT_LABEL: Record<string, string> = {
  plant_leadership: "Plant leadership", production: "Production", maintenance: "Maintenance", quality: "Quality",
  controls: "Controls", process_engineering: "Process engineering", continuous_improvement: "Improvement", npi: "Launch",
};

interface Row { key: string; label?: string }
const SIDEBAR = matrix.sidebar as unknown as Record<string, Row[]>;

/** The department's sidebar rows, in order (docs/departments.md). */
export function departmentRows(department: string): Row[] {
  return SIDEBAR[department] ?? SIDEBAR.production;
}

/** The department section: its own row, then My team and My department for leads and managers. */
export function areaKeys({ role, department, level }: Who): string[] {
  const dept = departmentFor(role, department);
  const leads = level ? level !== "individual" : role === "manager";
  const own = departmentRows(dept).map((r) => r.key);
  return leads ? [...own, "team", "department"] : own;
}

const ME = ["me", "my-work", "my-scorecard", "my-contribution", "goals", "my-alerts"];

export type SidebarSection = NavSection<SidebarKey>;

export function buildSections(who: Who, { can, admin, staff = false, me = {} }: { can: CanOpen; admin: boolean | null; staff?: boolean; me?: Me }): SidebarSection[] {
  const dept = departmentFor(who.role, who.department);
  const rows = departmentRows(dept);
  const labelOf = new Map(rows.filter((r) => r.label).map((r) => [r.key, r.label!]));
  const personal = (key: string) => {
    const item = pageByKey(key)!.item;
    return item.dynamic === "person" && me.userId ? { ...item, match: [`/people/${encodeURIComponent(me.userId)}`] } : item;
  };
  const area = areaKeys(who).filter(can).map((key) => {
    const item = pageByKey(key)!.item;
    return labelOf.has(key) ? { ...item, label: labelOf.get(key)! } : item;
  });
  const inArea = new Set(area.map((i) => i.key));
  const sections: SidebarSection[] = [
    { key: "me", label: "Me", icon: "home", items: ME.filter((k) => can(k) && !inArea.has(k)).map(personal) },
    { key: "area", label: DEPARTMENT_LABEL[dept] ?? "My area", icon: "plants", items: area },
    // Setup is for admins; an unknown admin flag (dev mode) locks nobody out.
    // Brief 392: `can` offers Admin to Racklore staff only, and they need not be their company's owner (`staff`).
    { key: "setup", label: "Setup", icon: "settings", items: (admin !== false ? ["org", "settings", "admin"] : staff ? ["admin"] : []).filter(can).map((k) => pageByKey(k)!.item) },
  ];
  return sections.filter((s) => s.items.length > 0);
}
