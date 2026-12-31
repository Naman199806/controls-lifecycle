/**
 * Brief 230: who opens which page, as pure rules. The table is `matrix.json`, written from `rules/access.py` (a Python
 * test fails when they differ), so the web and the server answer the same way. This shapes what people see; the server
 * decides what they get.
 */
import matrix from "./matrix.json" with { type: "json" };

export type Access = "open" | "read-only" | "none";
export interface Row { key: string; label: string; why: string; widen: boolean; routes: string[]; unplaced: string; cells: Record<string, Record<string, string>> }

export const ROWS = matrix.pages as unknown as Row[];
export const DEPARTMENTS: string[] = matrix.departments;
export const LEVELS: string[] = matrix.levels;
const ALIASES = matrix.aliases as unknown as Record<string, [string, string]>;
const BY_KEY = new Map(ROWS.map((r) => [r.key, r]));
export const pageRow = (key: string): Row | null => BY_KEY.get(key) ?? null;

export interface Viewer { department: string | null; level: string; admin: boolean; hasReports: boolean }

/** A department and level directly, else the old role (persona) as its alias. */
export function viewerFor(o: { department?: string | null; level?: string | null; persona?: string | null; admin?: boolean; hasReports?: boolean }): Viewer {
  const alias = !o.department && o.persona ? ALIASES[o.persona] : undefined;
  const department = o.department ?? alias?.[0] ?? null;
  const level = o.level ?? alias?.[1] ?? "individual";
  return { department, level, admin: !!o.admin, hasReports: o.hasReports ?? level !== "individual" };
}

/** One caller's answers, as `GET /access/me` gives them (or as the demo computes them). */
export interface AccessView {
  userId: string;
  admin: boolean;
  department: string | null;
  level: string;
  pages: Record<string, Access>;
  departments: Record<string, Access>;
  departmentIds: Record<string, string>;
  /** null: everyone. */
  visiblePeople: string[] | null;
  adminName: string;
  /** Brief 386: reads the server would refuse this person (`refused` on GET /access/me). Absent: not known. */
  refused?: string[];
}

/** Whether a page part may ask `read` (a route template or path). Only the server's list says no. */
export const mayRead = (view: AccessView | null, read: string): boolean => !view?.refused?.includes(read);

/** Racklore's own pages ask this; only staff may (`refused` on GET /access/me). */
export const STAFF_READ = "/admin/pilots";

/** The read a page cannot do without (the one its own `MayRead` names): a link to a refused one is not shown. */
const PAGE_READS: Record<string, string> = {
  "/company": "/company/overview",
  "/departments": "/my-team/departments",
  "/settings/ai-usage": "/ai-usage",
  "/settings/api-keys": "/api-keys",
  "/settings/developers": "/v1/webhooks",
  "/settings/integrations": "/integrations",
  "/settings/integrations/connections": "/connections",
  "/settings/integrations/partners": "/partners",
};

/**
 * Brief 392: whether a menu, tab or crumb may offer `href`: the page matrix and the server's refused list both let this
 * person open it. Admin pages are Racklore's and are never offered before that is known; other pages are, until then.
 */
export function linkOpens(view: AccessView | null, href: string): boolean {
  const path = clean(href);
  if (path === "/admin" || path.startsWith("/admin/")) return !!view && (view.refused ? mayRead(view, STAFF_READ) : view.admin);
  if (!view) return true;
  const read = PAGE_READS[path];
  return (!read || mayRead(view, read)) && accessForPath(path, view)?.access !== "none";
}

const cell = (row: Row, v: Viewer): Access =>
  (v.department ? row.cells[v.department]?.[v.level] ?? "none" : row.unplaced) as Access;

export function accessFor(key: string, v: Viewer): Access {
  if (v.admin) return "open";
  const row = pageRow(key);
  if (!row) return "none";
  if ((key === "team" || key === "one-pagers") && v.hasReports) return "open";
  return cell(row, v);
}

/** The demo's answers for a viewer, computed from the same table. */
export function viewOf(v: Viewer, who: { userId: string; adminName: string; visiblePeople: string[] | null }): AccessView {
  const pages = Object.fromEntries(ROWS.map((r) => [r.key, accessFor(r.key, v)]));
  const departments = Object.fromEntries(DEPARTMENTS.map((d) => [d, v.department === d ? "open" as const : accessFor("department", v)]));
  return { ...who, admin: v.admin, department: v.department, level: v.level, pages, departments, departmentIds: {} };
}

function pattern(route: string): { rx: RegExp; score: number } {
  const deep = route.endsWith("/*");
  const parts = (deep ? route.slice(0, -2) : route).split("/").filter(Boolean)
    .map((s) => (s.startsWith("[") ? "[^/]+" : s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")));
  const literal = parts.filter((p) => p !== "[^/]+").length;
  return { rx: new RegExp(`^/${parts.join("/")}${deep ? "(?:/.*)?" : ""}$`), score: literal * 100 + parts.length * 10 + (deep ? 0 : 1) };
}

const ROUTES = [
  ...ROWS.flatMap((r) => r.routes.map((route) => ({ ...pattern(route), key: r.key as string | null }))),
  ...(matrix.public as string[]).map((route) => ({ ...pattern(route), key: null as string | null })),
];

const clean = (path: string) => path.split(/[?#]/)[0].replace(/\/+$/, "") || "/";

/** The page key a path belongs to (the most specific wins), or null: public, or not a page. */
export function pageForPath(pathname: string): string | null {
  const path = clean(pathname);
  let best: { score: number; key: string | null } | null = null;
  for (const r of ROUTES) if (r.rx.test(path) && (!best || r.score > best.score)) best = r;
  return best?.key ?? null;
}

/** Open to every department and level: these render at once, without waiting to learn who is looking. */
export function openToAll(key: string): boolean {
  const r = pageRow(key);
  if (!r || key === "people" || key === "department") return false;
  return r.unplaced === "open" && Object.values(r.cells).every((c) => Object.values(c).every((a) => a === "open"));
}

const segment = (path: string, n: number) => decodeURIComponent(clean(path).split("/")[n] ?? "");

/** The answer for a path: the page's row, narrowed to the department or person the address names. */
export function accessForPath(pathname: string, view: AccessView): { key: string; label: string; access: Access } | null {
  const key = pageForPath(pathname);
  if (!key) return null;
  const label = pageRow(key)!.label;
  let access = view.pages[key] ?? "none";
  if (view.admin) return { key, label, access: "open" };
  if (key === "department") {
    const id = segment(pathname, 2);
    const dept = view.departmentIds[id] ?? id.replace(/^dept-/, "");
    access = view.departments[dept] ?? access;
  }
  const person = key === "people" ? segment(pathname, 2) : key === "team" && !["", "projects"].includes(segment(pathname, 2)) ? segment(pathname, 2) : null;
  if (person && view.visiblePeople && !view.visiblePeople.includes(person)) access = "none";
  return { key, label, access };
}

/** For menus and search. Not known yet (null): show it, the guard and the server still decide. */
export function canOpenIn(view: AccessView | null, key: string): boolean {
  if (!view) return true;
  if (view.admin) return true;
  if (key === "department" && Object.values(view.departments).some((a) => a !== "none")) return true;
  return (view.pages[key] ?? "none") !== "none";
}

const WRITE_WORDS = /^\s*(\+\s*)?(add|new|create|save|delete|remove|edit|approve|reject|import|upload|publish|assign|mark|submit|send|rename|move|revoke|close ticket)\b/i;

/** Whether a control's label says it changes something: hidden on read-only pages. */
export const isWriteLabel = (label: string | null | undefined): boolean => WRITE_WORDS.test(label ?? "");
