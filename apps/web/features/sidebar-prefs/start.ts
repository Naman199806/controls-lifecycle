/**
 * Brief 375: the sidebar each role starts with. At most seven entries (Home, what the person pinned, these, and All
 * pages), chosen by the person's commonest tasks. Everything else is under All pages and in search. Pure: unit-tested.
 */
import type { NavItem, NavSection, SidebarKey } from "../../components/shell/nav-items";
import type { Role } from "../roles/logic";
import type { CanOpen } from "./logic";
import { pageByKey, PAGES } from "./pages";
import { departmentFor, departmentRows, type SidebarSection } from "./sections";

export const MAX_ENTRIES = 7;

/** In the order they are offered. A list longer than the room is a fallback for pages the person cannot open. */
const START: Record<string, string[]> = {
  operator: ["rounds", "incidents", "floor", "capture", "book"],
  production: ["my-lines", "weekly-review", "tickets", "floor", "rounds"],
  maintenance: ["my-work", "work-orders", "incidents", "spares", "my-machines"],
  plant_leadership: ["plant", "weekly-review", "reports", "projects", "goals"],
  quality: ["tickets", "incidents", "reports", "weekly-review", "book"],
  controls: ["connect-data", "data-health", "settings", "what-changed", "tickets", "machines"],
  process_engineering: ["book", "eng-changes", "changeovers", "machines", "kpi-library"],
  continuous_improvement: ["projects", "ideas", "weekly-review", "reports", "results"],
  npi: ["launches", "launch-issues", "projects", "book", "machines"],
};

export interface Starter { role: Role | null; department: string | null; operator: boolean }

/** The start entries that go under the pins: none once the person's own pins fill the menu. */
export function startItems({ role, department, operator }: Starter, can: CanOpen, pinned: string[]): NavItem[] {
  const dept = departmentFor(role, department);
  const list = operator ? START.operator : (START[dept] ?? START.production);
  const named = new Map(departmentRows(dept).filter((r) => r.label).map((r) => [r.key, r.label!]));
  const room = Math.max(0, MAX_ENTRIES - 1 - pinned.length);   // one of the seven is All pages
  return list.filter((k) => !pinned.includes(k) && can(k)).slice(0, room).map((k) => {
    const item = pageByKey(k)!.item;
    return named.has(k) ? { ...item, label: named.get(k)! } : item;
  });
}

const address = (i: NavItem) => `${i.href}|${i.lineHref ?? ""}|${i.dynamic ?? ""}`;

/** The pages All pages would otherwise miss: everything openable that no section holds, each address once. */
export function restSection(sections: SidebarSection[], can: CanOpen): NavSection<SidebarKey> {
  const seen = new Set(sections.flatMap((s) => s.items).map(address));
  const items: NavItem[] = [];
  for (const { key, item } of PAGES) {
    if (key === "home" || !can(key) || seen.has(address(item))) continue;
    seen.add(address(item));
    items.push(item);
  }
  return { key: "rest", label: "Other pages", icon: "more", items };
}
