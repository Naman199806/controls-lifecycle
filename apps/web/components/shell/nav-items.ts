/**
 * Brief 231: the sidebar is a Pinned strip over five fixed sections (features/sidebar-prefs/sections.ts) built from
 * `NAV_SECTIONS` (at the end of this file), the module map of every page. The brief-103/104 groups below (`NAV_GROUPS`,
 * `NAV_ITEMS`, `navGroups`, `activeItem`) are kept because pilot focus (141), search and the line hierarchy read them.
 *
 * App shell navigation (briefs 103, 104): four groups, eleven items at most. Pure data + matching so it can be
 * unit-tested; every app route maps to exactly one item of the engineer sidebar (see nav-items.test.ts). Pages
 * that left the sidebar (Plants, Installed base, Upload, Capture, ...) keep their URLs and light up the item that
 * now holds them. Brief 104: each persona gets its own short sidebar (`navGroups`); a persona never hides a page,
 * search still reaches everything the caller is allowed to see.
 */
import type { Persona } from "@/features/personas/logic";

export type NavIcon =
  | "home" | "lines" | "plants" | "devices" | "review" | "capture" | "upload" | "walkdown" | "workorders"
  | "alerts" | "spares" | "settings" | "incidents" | "search" | "sourcing" | "fixtures" | "more" | "work" | "reports"
  | "machines" | "floor" | "hmi" | "voice" | "usecases" | "roi" | "installed" | "migrate" | "admin" | "itreview"
  | "maintenance" | "improve" | "data" | "book";

export interface NavItem {
  /** Brief 221: the stable id a pin is saved under. */
  key?: string;
  /** Other names "Go to…" finds it by. */
  aliases?: string[];
  /** Line pages: the `/lines/{id}/<seg>` page that lights it in the sidebar ("" = any line page). */
  seg?: string;
  href: string;
  label: string;
  icon: NavIcon;
  /** Other route prefixes that belong to this item (e.g. machine pages live under Lines). */
  also?: string[];
  /** Route prefixes that light this item up instead of `href` + `also` (the link opens a page another item owns). */
  match?: string[];
  /** Opens `/lines/{line}{lineHref}` when a line is known (current, last or home line); `href` otherwise. */
  lineHref?: string;
  badge?: "review" | "alerts";
  /** Brief 231: the link depends on who is looking: my own record, my department, or my department's queue. */
  dynamic?: "person" | "department" | "queue";
  /** Shown only to owners and admins (and when the role is unknown). */
  admin?: boolean;
}

export interface NavGroup { label: string; items: NavItem[] }

export const NAV_GROUPS: NavGroup[] = [
  { label: "Work", items: [
    { href: "/", label: "Home", icon: "home" },
    { href: "/lines", label: "Lines", icon: "lines", also: ["/plants", "/machines", "/voice", "/reports", "/hmi", "/use-cases", "/roi", "/projects", "/company", "/departments", "/goals", "/me/scorecard", "/team", "/people", "/welcome"] },
    { href: "/incidents", label: "Incidents", icon: "incidents", also: ["/my-work"] },
    { href: "/review", label: "Review", icon: "review", badge: "review", also: ["/workspace"] },
    { href: "/alerts", label: "Alerts", icon: "alerts", badge: "alerts", also: ["/me/alerts"] },
    { href: "/book", label: "Line book", icon: "book", also: ["/lines/book"] },
  ] },
  { label: "Parts", items: [
    { href: "/spares", label: "Spares", icon: "spares" },
    { href: "/select", label: "Find a part", icon: "devices", also: ["/installed-base", "/devices"] },
    { href: "/sourcing", label: "Sourcing", icon: "sourcing" },
    { href: "/cad", label: "Fixtures and brackets", icon: "fixtures" },
  ] },
  { label: "Data", items: [
    { href: "/add-data", label: "Connect data", icon: "upload",
      also: ["/upload", "/import", "/capture", "/walkdown", "/work-orders", "/tickets", "/migrate", "/onboard", "/go-live"] },
  ] },
  { label: "Admin", items: [
    { href: "/settings/team", label: "Settings", icon: "settings", also: ["/settings", "/admin"] },
  ] },
];

export const NAV_ITEMS: NavItem[] = NAV_GROUPS.flatMap((g) => g.items);

const SETTINGS: NavGroup = NAV_GROUPS[NAV_GROUPS.length - 1];

/** Manager: the plant in numbers and the story behind them. */
const MANAGER_GROUPS: NavGroup[] = [
  { label: "Work", items: [
    { href: "/", label: "Home", icon: "home" },
    { href: "/lines", label: "Lines", icon: "lines", also: ["/plants", "/machines", "/voice", "/hmi", "/company", "/team", "/departments", "/people", "/welcome"] },
    { href: "/incidents", label: "Incidents", icon: "incidents" },
    { href: "/reports", label: "Reports", icon: "reports" },
    { href: "/book", label: "Line book", icon: "book", also: ["/lines/book"] },
  ] },
];

/** Maintenance technician: today's work and the parts to do it. */
const MAINTENANCE_GROUPS: NavGroup[] = [
  { label: "Work", items: [
    { href: "/my-work", label: "My work", icon: "work" },
    { href: "/incidents", label: "Incidents", icon: "incidents" },
    { href: "/book", label: "Line book", icon: "book", also: ["/lines/book"] },
  ] },
  { label: "Parts", items: [
    { href: "/select", label: "Find a part", icon: "devices", also: ["/installed-base", "/devices"] },
    { href: "/spares", label: "Spares", icon: "spares" },
  ] },
];

/**
 * The sidebar for a persona. Settings shows for tenant owners and admins (and when the role is unknown, e.g. dev
 * mode or an API key, so nobody is locked out of it by a UI guess). Engineers get the brief-103 sidebar.
 */
export function navGroups(persona: Persona | null | undefined, opts: { admin?: boolean | null } = {}): NavGroup[] {
  const base = persona === "manager" ? MANAGER_GROUPS : persona === "maintenance" ? MAINTENANCE_GROUPS : NAV_GROUPS.slice(0, -1);
  return opts.admin === false ? base : [...base, SETTINGS];
}

const under = (path: string, prefix: string) => path === prefix || path.startsWith(`${prefix}/`);
const normal = (pathname: string | null | undefined) => (pathname ?? "").split(/[?#]/)[0].replace(/\/+$/, "") || "/";

/** True when `pathname` is inside this item's section. Home matches only "/". */
export function isActive(item: NavItem, pathname: string | null | undefined): boolean {
  const path = normal(pathname);
  if (item.href === "/") return path === "/";
  return (item.match ?? [item.href, ...(item.also ?? [])]).some((p) => under(path, p));
}

/** The one item a path belongs to, or null for chrome-free pages (sign-in, onboarding, OEM portal). */
export function activeItem(pathname: string | null | undefined): NavItem | null {
  return NAV_ITEMS.find((i) => isActive(i, pathname)) ?? null;
}

export interface PhoneItem { label: string; icon: NavIcon; href?: string; action?: "search" | "more" }

/** Phone bottom bar. "search" opens the command palette, "more" opens the full sidebar drawer. */
export const PHONE_BAR: PhoneItem[] = [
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

/** Phone bar per persona: maintenance gets My work first and Spares instead of Lines. */
export function phoneBar(persona: Persona | null | undefined): PhoneItem[] {
  if (persona !== "maintenance") return PHONE_BAR;
  return [
    { label: "My work", icon: "work", href: "/my-work" },
    { label: "Incidents", icon: "incidents", href: "/incidents" },
    { label: "Spares", icon: "spares", href: "/spares" },
    { label: "Search", icon: "search", action: "search" },
    { label: "More", icon: "more", action: "more" },
  ];
}

/* ---------------------------------------------------------------------------------------------------------------
 * Brief 162: sections that fold open. Home stays on top, alone; every module sits in one of six sections.
 * --------------------------------------------------------------------------------------------------------------- */

export type SectionKey = "plant" | "maintenance" | "improve" | "parts" | "data" | "other";

/** Brief 231: the five sidebar sections. */
export type SidebarKey = "me" | "area" | "work" | "know" | "setup" | "rest" | "all";

export interface NavSection<K extends string = SectionKey> { key: K; label: string; icon: NavIcon; items: NavItem[] }

export const HOME_ITEM: NavItem = { key: "home", href: "/", label: "Home", icon: "home" };

/**
 * The module map: every page with its stable key. The sidebar picks from it by key (features/sidebar-prefs/sections),
 * search and Customize list all of it, and the role banner reads the group labels' keys. Items with `match: []` never
 * claim an address by itself. Merged pages (brief 231): Plant takes over Plant overview and Plants and lines, Weekly
 * review takes over Review, Connect data takes over Add data (old keys: KEY_ALIASES in sidebar-prefs/pages).
 */
export const NAV_SECTIONS: NavSection[] = [
  { key: "plant", label: "Lines and plant", icon: "plants", items: [
    { key: "my-lines", href: "/my-lines", label: "My lines", icon: "lines", seg: "" },
    { key: "plant", href: "/plant", label: "Plant", icon: "plants", also: ["/plants", "/lines"], aliases: ["Plants and lines", "Plant overview"] },
    { key: "company", href: "/company", label: "Company", icon: "reports" },
    { key: "projects", href: "/projects", label: "Projects", icon: "work", seg: "projects" },
    { key: "team", href: "/team", label: "My team", icon: "work", also: ["/people", "/welcome"] },
    { key: "department", href: "/departments", label: "My department", icon: "plants", dynamic: "department" },
    { key: "departments", href: "/departments", label: "Departments", icon: "plants" },
    // Brief 246: the people list is the team page; /people/<id> is each person's own page (My contribution claims mine).
    { key: "people", href: "/team", label: "People", icon: "work", match: [] },
    { key: "machines", href: "/machines", label: "Machines", icon: "machines" },
    // The same list, as maintenance's own entry under My area.
    { key: "my-machines", href: "/machines", label: "My machines", icon: "machines" },
    { key: "floor", href: "/floor", label: "Floor view", icon: "floor" },
    { key: "rounds", href: "/floor/rounds", label: "Operator rounds", icon: "walkdown", lineHref: "/rounds", seg: "rounds" },
    { key: "changeovers", href: "/lines", label: "Changeovers", icon: "migrate", lineHref: "/changeovers", seg: "changeovers", match: [] },
    { key: "walkdown", href: "/walkdown", label: "Walkdown", icon: "walkdown" },
    { key: "book", href: "/book", label: "Line book", icon: "book", also: ["/lines/book"], seg: "book" },
    // Brief 246: department entries that open the nearest existing page until their own page is built (`match: []`: they
    // never claim an address, so the page keeps lighting its own entry).
    { key: "fault-history", href: "/machines", label: "Fault history", icon: "book", match: [] },
    { key: "launches", href: "/projects", label: "Launches", icon: "work", match: [] },
    { key: "ideas", href: "/projects", label: "Ideas", icon: "improve", match: [] },
  ] },
  { key: "maintenance", label: "Fix", icon: "maintenance", items: [
    // Work orders are one ticket kind: /work-orders opens Tickets filtered to them.
    { key: "tickets", href: "/tickets", label: "Tickets", icon: "workorders", aliases: ["Work orders"] },
    { key: "work-orders", href: "/work-orders", label: "Work orders", icon: "workorders" },
    { key: "launch-issues", href: "/tickets", label: "Launch issues and PPAP", icon: "workorders", match: [] },
    { key: "eng-changes", href: "/tickets", label: "Engineering changes", icon: "workorders", match: [] },
    { key: "incidents", href: "/incidents", label: "Incidents", icon: "incidents" },
    { key: "my-work", href: "/my-work", label: "My work", icon: "work" },
    { key: "pm", href: "/lines", label: "PM", icon: "maintenance", lineHref: "/pm", seg: "pm", match: [] },
    { key: "department-queue", href: "/departments", label: "Department queue", icon: "work", dynamic: "queue", match: [] },
    { key: "capture", href: "/capture", label: "Capture a fix", icon: "capture" },
  ] },
  { key: "improve", label: "Improve", icon: "improve", items: [
    { key: "me", href: "/me", label: "My overview", icon: "home" },
    { key: "my-scorecard", href: "/me/scorecard", label: "My scorecard", icon: "roi" },
    { key: "my-contribution", href: "/me", label: "My contribution", icon: "reports", dynamic: "person", match: [] },
    { key: "goals", href: "/goals", label: "My goals", icon: "roi", aliases: ["Goals"] },
    { key: "my-alerts", href: "/me/alerts", label: "My alerts", icon: "alerts", badge: "alerts" },
    { key: "weekly-review", href: "/review", label: "Weekly review", icon: "review", lineHref: "/review", seg: "review", badge: "review", also: ["/workspace"], aliases: ["Review"] },
    { key: "alerts", href: "/alerts", label: "Alerts", icon: "alerts", badge: "alerts" },
    { key: "reports", href: "/reports", label: "Reports", icon: "reports" },
    { key: "results", href: "/reports", label: "Results", icon: "reports", match: [] },
    { key: "kpi-library", href: "/settings/kpis", label: "KPI library", icon: "roi" },
  ] },
  { key: "parts", label: "Parts", icon: "spares", items: [
    { key: "select", href: "/select", label: "Find a part", icon: "devices" },
    { key: "spares", href: "/spares", label: "Parts", icon: "spares", aliases: ["Spares"] },
    { key: "installed-base", href: "/installed-base", label: "Installed base", icon: "installed", also: ["/devices"] },
    { key: "sourcing", href: "/sourcing", label: "Sourcing", icon: "sourcing", seg: "sourcing" },
  ] },
  { key: "data", label: "Data & setup", icon: "data", items: [
    { key: "connect-data", href: "/add-data", label: "Connect data", icon: "data", also: ["/upload", "/import", "/onboard", "/go-live"], seg: "data", aliases: ["Add data", "Uploads"] },
    { key: "data-health", href: "/lines", label: "Data health", icon: "admin", lineHref: "/data-health", seg: "data-health", match: [] },
    { key: "what-changed", href: "/lines", label: "What changed", icon: "migrate", lineHref: "/changes", seg: "changes", match: [] },
    { key: "org", href: "/settings/org", label: "Org", icon: "work" },
    { key: "settings", href: "/settings/team", label: "Settings", icon: "settings", // The IT review runs from the pilot plan under Settings; its reviewer page (/it-review/<token>) lights this item.
    match: ["/settings", "/it-review"], admin: true },
    // No /admin index page: the link opens Pilots, and every /admin page lights the item up.
    { key: "admin", href: "/admin/pilots", label: "Admin", icon: "admin", match: ["/admin"], admin: true },
  ] },
  { key: "other", label: "Other", icon: "more", items: [
    { key: "hmi", href: "/hmi", label: "HMI screens", icon: "hmi" },
    { key: "voice", href: "/voice", label: "Voice notes", icon: "voice" },
    { key: "use-cases", href: "/use-cases", label: "Use cases", icon: "usecases" },
    { key: "roi", href: "/roi", label: "ROI", icon: "roi" },
    { key: "cad", href: "/cad", label: "Fixtures and brackets", icon: "fixtures" },
    { key: "migrate", href: "/migrate", label: "Move from another system", icon: "migrate" },
  ] },
];

/** Every module, Home first. */
export const SECTION_ITEMS: NavItem[] = [HOME_ITEM, ...NAV_SECTIONS.flatMap((s) => s.items)];

/** Top-level app folders that are public, sign-in or chrome-free: not in the sidebar on purpose. */
export const PUBLIC_FOLDERS = ["login", "auth", "invite", "try", "embed", "screen", "onboard", "onboarding", "oem", "design", "workspace", "me", "unsubscribe", "trust", "before-visit"];

/** The module a path belongs to, the longest matching address winning (/floor/rounds is Operator rounds), or null. */
export function sectionItem(pathname: string | null | undefined): NavItem | null {
  const hits = SECTION_ITEMS.filter((i) => isActive(i, pathname));
  const reach = (i: NavItem) => Math.max(0, ...(i.match ?? [i.href, ...(i.also ?? [])]).filter((p) => under(normal(pathname), p)).map((p) => p.length));
  return hits.sort((a, b) => reach(b) - reach(a))[0] ?? null;
}

/** The section holding a path, or null (Home, public pages). */
export function sectionOf(pathname: string | null | undefined): SectionKey | null {
  const item = sectionItem(pathname);
  if (!item) return null;
  return NAV_SECTIONS.find((s) => s.items.includes(item))?.key ?? null;
}

/** Brief 173: the home roles (mirrors features/roles; a plain union so the shell data stays dependency-free). */
export type HomeRole = "manager" | "maintenance" | "line-owner" | "quality" | "controls";
/** Brief 200: the two roles added after 183. Role decides what you see; team decides what lands on you. */
export type NavRole = HomeRole;

/**
 * Brief 183: the pages each role usually uses. A module-map group lists the hrefs ("all" = every item). It only drives
 * the "usually used by" banner; what is shown is `canOpen` (brief 230). Owners and admins also count for Data & setup.
 * Your own pages (PERSONAL) are everybody's.
 */
export const ROLE_NAV: Record<NavRole, Partial<Record<SectionKey, string[] | "all">>> = {
  manager: { plant: ["/plant", "/company", "/projects", "/book", "/team", "/departments"], maintenance: ["/tickets", "/work-orders"], improve: "all" },
  maintenance: { plant: "all", maintenance: "all", parts: "all" },
  "line-owner": { plant: "all", maintenance: ["/tickets", "/work-orders", "/incidents"], improve: "all" },
  // Brief 200. Quality: the plant, quality holds and rework (tickets), incidents, improve. Controls: the plant, PLC changes and
  // what changed (weekly review, alerts), and data and connections (Data & setup).
  quality: { plant: ["/plant", "/company", "/projects", "/machines", "/floor/rounds", "/book"], maintenance: ["/tickets", "/work-orders", "/incidents", "/departments"], improve: "all" },
  controls: { plant: "all", maintenance: ["/tickets", "/work-orders", "/incidents", "/departments"], improve: ["/review", "/alerts"], data: "all" },
};

const PERSONAL = new Set(["me", "my-work", "my-scorecard", "my-contribution", "goals", "my-alerts"]);

/** True when this role's sidebar holds the item. No role (still loading) sees everything. */
export function roleSeesItem(role: NavRole | null | undefined, admin: boolean | null | undefined, section: SectionKey, item: NavItem): boolean {
  if (!role || PERSONAL.has(item.key ?? "")) return true;
  if (section === "data" && admin === true) return true;
  const rule = ROLE_NAV[role][section];
  return rule === "all" || (Array.isArray(rule) && rule.includes(item.href));
}

/** The section holding a module, or null (Home). */
export function sectionKeyOfItem(item: NavItem): SectionKey | null {
  return NAV_SECTIONS.find((s) => s.items.includes(item))?.key ?? null;
}

/** Whether a path belongs to a module this role's sidebar does not hold. Home and pages outside the sidebar are never hidden. */
export function pageHiddenForRole(pathname: string | null | undefined, role: NavRole | null | undefined, admin: boolean | null | undefined): boolean {
  if (!role) return false;
  const item = sectionItem(pathname);
  const key = item ? sectionKeyOfItem(item) : null;
  return !!item && !!key && !roleSeesItem(role, admin, key, item);
}

/** The roles whose sidebar holds the module a path belongs to (empty: only admins, or not a sidebar page). */
export function rolesForPath(pathname: string | null | undefined): NavRole[] {
  const item = sectionItem(pathname);
  const key = item ? sectionKeyOfItem(item) : null;
  if (!item || !key) return [];
  return (["line-owner", "manager", "maintenance", "quality", "controls"] as NavRole[]).filter((r) => roleSeesItem(r, false, key, item));
}

/**
 * Pilot focus (brief 141): the five sit on top; a module stays in its section only if focus keeps it under More,
 * and not if one of the five already covers its pages.
 */
export function focusKeep(five: NavItem[], more: NavItem[]): (item: NavItem) => boolean {
  return (item) => {
    const own = item.match?.[0] ?? item.href;
    return !five.some((f) => isActive(f, own)) && more.some((m) => isActive(m, own));
  };
}

/** Who the dynamic links are about (brief 231). Anything unknown falls back to the item's `href`. */
export interface Me { userId?: string | null; departmentId?: string | null; departmentKey?: string | null }

/** Where a module's link goes: mine when it is dynamic, its line page when a line is known, else its href. */
export function moduleHref(item: NavItem, lineId: string | null | undefined, me: Me = {}): string {
  const enc = encodeURIComponent;
  if (item.dynamic === "person" && me.userId) return `/people/${enc(me.userId)}`;
  if (item.dynamic === "department" && me.departmentId) return `/departments/${enc(me.departmentId)}`;
  if (item.dynamic === "queue" && me.departmentKey) return `/departments/${enc(me.departmentKey)}/work`;
  return item.lineHref !== undefined && lineId ? `/lines/${enc(lineId)}${item.lineHref}` : item.href;
}

export const SECTIONS_KEY = "rl.nav.sections";

export type StoredSections = Partial<Record<SidebarKey, boolean>>;

const SECTION_KEYS = new Set<string>(["me", "area", "work", "know", "setup", "rest", "all"]);

/** The remembered open/shut map from localStorage; anything unreadable is ignored. */
export function parseStoredSections(raw: string | null | undefined): StoredSections | null {
  if (!raw) return null;
  try {
    const v: unknown = JSON.parse(raw);
    if (!v || typeof v !== "object" || Array.isArray(v)) return null;
    const out: StoredSections = {};
    for (const [k, open] of Object.entries(v as Record<string, unknown>)) {
      if (SECTION_KEYS.has(k) && typeof open === "boolean") out[k as SidebarKey] = open;
    }
    return out;
  } catch {
    return null;
  }
}

/**
 * Whether a section is open. The section holding the current page is always open (unless the person folded it
 * on this page); otherwise the remembered choice, else open. All pages (brief 375) starts shut; `inAll` says the
 * current page is only in there, which opens it like a section holding the page.
 */
export function isSectionOpen(key: SidebarKey, s: { current: SidebarKey | null; stored: StoredSections | null; foldedHere?: SidebarKey | null; inAll?: boolean }): boolean {
  if (key === s.current || (key === "all" && s.inAll)) return s.foldedHere !== key;
  return s.stored?.[key] ?? key !== "all";
}

export interface BadgeCounts { review: { count: number | null; more?: boolean }; alerts: number | null }

/** A shut section's header count: its badges added up ("50+" when the review queue has more pages). */
export function sectionBadge(section: { items: NavItem[] }, counts: BadgeCounts): string | null {
  let n = 0;
  let more = false;
  for (const i of section.items) {
    if (i.badge === "review" && counts.review.count) { n += counts.review.count; more ||= !!counts.review.more; }
    if (i.badge === "alerts" && counts.alerts) n += counts.alerts;
  }
  return pendingLabel(n, more);
}

/**
 * "Go to…": modules whose name holds the query, names that start with it first, then a word that starts with it,
 * then the rest; sidebar order otherwise. Blank query: nothing.
 */
export function matchModules(query: string, items: NavItem[] = SECTION_ITEMS): NavItem[] {
  const q = query.trim().toLowerCase();
  if (!q) return [];
  const rankOne = (label: string) => {
    const l = label.toLowerCase();
    if (l.startsWith(q)) return 0;
    if (l.split(/\s+/).some((w) => w.startsWith(q))) return 1;
    return l.includes(q) ? 2 : -1;
  };
  const rank = (item: NavItem) => {
    const all = [item.label, ...(item.aliases ?? [])].map(rankOne).filter((r) => r >= 0);
    return all.length ? Math.min(...all) : -1;
  };
  return items
    .map((item, i) => ({ item, i, r: rank(item) }))
    .filter((x) => x.r >= 0)
    .sort((a, b) => a.r - b.r || a.i - b.i)
    .map((x) => x.item);
}

/** True when a key press should go to the element, not to the "/" shortcut (text fields, selects, editors). */
export function isTypingTarget(el: { tagName?: string; isContentEditable?: boolean; type?: string } | null | undefined): boolean {
  if (!el?.tagName) return false;
  const tag = el.tagName.toUpperCase();
  if (tag === "TEXTAREA" || tag === "SELECT" || el.isContentEditable) return true;
  if (tag !== "INPUT") return false;
  return !["button", "checkbox", "radio", "submit", "reset", "range", "color", "file"].includes((el.type ?? "text").toLowerCase());
}
