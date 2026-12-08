/** App shell navigation. Pure data + matching so it can be unit-tested. */
export type NavIcon = "home" | "plants" | "devices" | "review" | "capture" | "upload" | "walkdown" | "workorders" | "alerts" | "spares" | "settings";

export interface NavItem {
  href: string;
  label: string;
  icon: NavIcon;
  /** Other route prefixes that belong to this section (e.g. machine pages live under Plants). */
  also?: string[];
  /** Shows the pending review count. */
  badge?: "review" | "alerts";
}

export const NAV_ITEMS: NavItem[] = [
  { href: "/", label: "Home", icon: "home" },
  { href: "/plants", label: "Plants", icon: "plants", also: ["/lines", "/machines"] },
  { href: "/installed-base", label: "Installed base", icon: "devices", also: ["/devices"] },
  { href: "/spares", label: "Spares", icon: "spares" },
  { href: "/select", label: "Select a part", icon: "devices" },
  { href: "/cad", label: "Fixtures and brackets", icon: "spares" },
  { href: "/incidents", label: "Incidents", icon: "workorders" },
  { href: "/voice", label: "Voice", icon: "devices" },
  { href: "/sourcing", label: "Sourcing", icon: "spares" },
  { href: "/review", label: "Review", icon: "review", badge: "review" },
  { href: "/alerts", label: "Alerts", icon: "alerts", badge: "alerts" },
  { href: "/capture", label: "Capture", icon: "capture" },
  { href: "/upload", label: "Upload", icon: "upload", also: ["/import"] },
  { href: "/import/assets", label: "Import assets", icon: "upload" },
  { href: "/walkdown", label: "Walkdown", icon: "walkdown" },
  { href: "/work-orders", label: "Work orders", icon: "workorders" },
  { href: "/settings/team", label: "Settings", icon: "settings", also: ["/settings"] },
];

const under = (path: string, prefix: string) => path === prefix || path.startsWith(`${prefix}/`);

/** True when `pathname` is inside this item's section. Home matches only "/". */
export function isActive(item: NavItem, pathname: string | null | undefined): boolean {
  const path = (pathname ?? "").split(/[?#]/)[0].replace(/\/+$/, "") || "/";
  if (item.href === "/") return path === "/";
  return [item.href, ...(item.also ?? [])].some((p) => under(path, p));
}

/** "4", or "50+" when the API says there are more pages. Null hides the badge. */
export function pendingLabel(count: number | null, more = false): string | null {
  if (count == null || count <= 0) return null;
  return more ? `${count}+` : String(count);
}
