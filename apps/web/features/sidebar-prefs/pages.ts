/**
 * Brief 221: every page a person can pin, with a stable key (the keys are what the server stores, so never rename one).
 * The items come from the shell's module map (`NAV_SECTIONS`).
 */
import { NAV_SECTIONS, HOME_ITEM, type NavItem } from "../../components/shell/nav-items";

export interface Page { key: string; item: NavItem; group: string; admin: boolean }

export const PAGES: Page[] = [
  { key: HOME_ITEM.key!, item: HOME_ITEM, group: "", admin: false },
  ...NAV_SECTIONS.flatMap((s) => s.items.map((item) => ({ key: item.key!, item, group: s.label, admin: !!item.admin }))),
];

const BY_KEY = new Map(PAGES.map((p) => [p.key, p]));

export const pageByKey = (key: string): Page | null => BY_KEY.get(key) ?? null;

/** Brief 231 merged pages: pins and locks saved under an old key move to the page that took it over. */
export const KEY_ALIASES: Record<string, string> = {
  "my-line": "my-lines", lines: "plant", "plant-overview": "plant", review: "weekly-review", "add-data": "connect-data",
};

export const canonicalKey = (key: string): string => KEY_ALIASES[key] ?? key;
