/**
 * App shell navigation (brief 103): four groups, eleven items at most. Pure data + matching so it can be
 * unit-tested; every app route maps to exactly one item (see nav-items.test.ts). Pages that left the sidebar
 * (Plants, Installed base, Upload, Capture, ...) keep their URLs and light up the item that now holds them.
 */
export type NavIcon =
  | "home" | "lines" | "plants" | "devices" | "review" | "capture" | "upload" | "walkdown" | "workorders"
  | "alerts" | "spares" | "settings" | "incidents" | "search" | "sourcing" | "fixtures" | "more";

export interface NavItem {
  href: string;
  label: string;
  icon: NavIcon;
  /** Other route prefixes that belong to this item (e.g. machine pages live under Lines). */
  also?: string[];
  badge?: "review" | "alerts";
}

export interface NavGroup { label: string; items: NavItem[] }

export const NAV_GROUPS: NavGroup[] = [
  { label: "Work", items: [
    { href: "/", label: "Home", icon: "home" },
    { href: "/lines", label: "Lines", icon: "lines", also: ["/plants", "/machines", "/voice", "/reports", "/hmi"] },
    { href: "/incidents", label: "Incidents", icon: "incidents" },
    { href: "/review", label: "Review", icon: "review", badge: "review" },
    { href: "/alerts", label: "Alerts", icon: "alerts", badge: "alerts" },
  ] },
  { label: "Parts", items: [
    { href: "/spares", label: "Spares", icon: "spares" },
    { href: "/select", label: "Find a part", icon: "devices", also: ["/installed-base", "/devices"] },
    { href: "/sourcing", label: "Sourcing", icon: "sourcing" },
    { href: "/cad", label: "Fixtures and brackets", icon: "fixtures" },
  ] },
  { label: "Data", items: [
    { href: "/add-data", label: "Add data", icon: "upload",
      also: ["/upload", "/import", "/capture", "/walkdown", "/work-orders", "/migrate"] },
  ] },
  { label: "Admin", items: [
    { href: "/settings/team", label: "Settings", icon: "settings", also: ["/settings"] },
  ] },
];

export const NAV_ITEMS: NavItem[] = NAV_GROUPS.flatMap((g) => g.items);

const under = (path: string, prefix: string) => path === prefix || path.startsWith(`${prefix}/`);
const normal = (pathname: string | null | undefined) => (pathname ?? "").split(/[?#]/)[0].replace(/\/+$/, "") || "/";

/** True when `pathname` is inside this item's section. Home matches only "/". */
export function isActive(item: NavItem, pathname: string | null | undefined): boolean {
  const path = normal(pathname);
  if (item.href === "/") return path === "/";
  return [item.href, ...(item.also ?? [])].some((p) => under(path, p));
}

/** The one item a path belongs to, or null for chrome-free pages (sign-in, onboarding, OEM portal). */
export function activeItem(pathname: string | null | undefined): NavItem | null {
  return NAV_ITEMS.find((i) => isActive(i, pathname)) ?? null;
}

/** Phone bottom bar. "search" opens the command palette, "more" opens the full sidebar drawer. */
export const PHONE_BAR: { label: string; icon: NavIcon; href?: string; action?: "search" | "more" }[] = [
  { label: "Home", icon: "home", href: "/" },
  { label: "Lines", icon: "lines", href: "/lines" },
  { label: "Incidents", icon: "incidents", href: "/incidents" },
  { label: "Search", icon: "search", action: "search" },
  { label: "More", icon: "more", action: "more" },
];

/** "4", or "50+" when the API says there are more pages. Null hides the badge. */
export function pendingLabel(count: number | null, more = false): string | null {
  if (count == null || count <= 0) return null;
  return more ? `${count}+` : String(count);
}
