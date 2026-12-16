/**
 * Brief 221: every page a person can pin, with a stable key (the keys are what the server stores, so never rename one).
 * The items come from the shell's module map (`NAV_SECTIONS`); the section name is the sub-heading inside More tools.
 */
import { NAV_SECTIONS, HOME_ITEM, type NavItem } from "../../components/shell/nav-items";

export interface Page { key: string; item: NavItem; group: string; admin: boolean }

export const PAGES: Page[] = [
  { key: HOME_ITEM.key!, item: HOME_ITEM, group: "", admin: false },
  ...NAV_SECTIONS.flatMap((s) => s.items.map((item) => ({ key: item.key!, item, group: s.label, admin: !!item.admin }))),
];

const BY_KEY = new Map(PAGES.map((p) => [p.key, p]));

export const pageByKey = (key: string): Page | null => BY_KEY.get(key) ?? null;
