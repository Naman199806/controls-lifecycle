import { readdirSync, statSync } from "node:fs";
import { join, relative, sep } from "node:path";

/**
 * Every route under apps/web/app, as a crawl seed. Dynamic segments are filled from the offline
 * mock seed (features/plants/mock-db.ts, lib/mock.ts); a route whose segment has no known mock id
 * is not seeded and is reached only by following links.
 */
const APP_DIR = join(__dirname, "..", "..", "..", "apps", "web", "app");

/** Mock ids by the folder that holds the dynamic segment. */
const MOCK_IDS: Record<string, string> = {
  "lines/[id]": "line-a1",
  "people/[id]": "u-maria",
  "machines/[id]": "mach-press",
  "plants/[id]": "plant-akron",
  "incidents/[id]": "inc-capjam",
  "hmi/[machineId]": "mach-press",
  "hmi/setup/[machineId]": "mach-press",
  "voice/[lineId]": "line-a1",
  "sops/[sopId]": "sop-capjam",
};

export function appRoutes(dir = APP_DIR): string[] {
  const out: string[] = [];
  const walk = (d: string) => {
    for (const name of readdirSync(d)) {
      const full = join(d, name);
      if (statSync(full).isDirectory()) {
        if (name.startsWith("_") || name === "api") continue;
        walk(full);
      } else if (name === "page.tsx" || name === "page.ts") {
        const rel = relative(dir, d).split(sep).filter((s) => !/^\(.*\)$/.test(s)).join("/");
        out.push("/" + rel);
      }
    }
  };
  walk(dir);
  return out.sort();
}

/** Fill dynamic segments with mock ids; undefined when some segment has none. */
export function seedUrl(route: string): string | undefined {
  const parts = route.split("/").filter(Boolean);
  const filled: string[] = [];
  for (let i = 0; i < parts.length; i++) {
    const p = parts[i];
    if (!p.startsWith("[")) { filled.push(p); continue; }
    const key = `${parts.slice(Math.max(0, i - 2), i).join("/")}/${p}`;
    const short = `${parts[i - 1]}/${p}`;
    const id = MOCK_IDS[key] ?? MOCK_IDS[short];
    if (!id) return undefined;
    filled.push(id);
  }
  return "/" + filled.join("/");
}

/**
 * Brief 132: the crawl is split by route group so each test stays well under its 6-minute budget (one test per
 * group and width, run in parallel). A group owns the pages whose first path segment is listed; "other" is every
 * page no named group claims, so a new top-level route is crawled without anyone editing this list.
 */
export const ROUTE_GROUPS = {
  lines: ["lines"],
  machines: ["machines", "devices", "incidents", "work-orders", "installed-base", "hmi", "voice", "walkdown", "floor"],
  admin: ["settings", "oem", "embed", "workspace", "it-review", "invite", "login", "onboard", "onboarding", "design"],
} as const;
export type RouteGroup = keyof typeof ROUTE_GROUPS | "other";
export const GROUP_NAMES: RouteGroup[] = [...(Object.keys(ROUTE_GROUPS) as (keyof typeof ROUTE_GROUPS)[]), "other"];

/** The one group a path (or route pattern) belongs to. */
export function routeGroup(path: string): RouteGroup {
  const first = path.split(/[?#]/)[0].split("/").filter(Boolean)[0] ?? "";
  for (const name of Object.keys(ROUTE_GROUPS) as (keyof typeof ROUTE_GROUPS)[]) {
    if ((ROUTE_GROUPS[name] as readonly string[]).includes(first)) return name;
  }
  return "other";
}

/** Seeds for the crawl. Live mode (LIVE_API=1) has no mock ids: static routes only, links do the rest. */
export function seedUrls(live = process.env.LIVE_API === "1", group?: RouteGroup): string[] {
  const routes = live ? appRoutes().filter((r) => !r.includes("[")) : appRoutes();
  const urls = routes.map(seedUrl).filter((u): u is string => !!u);
  return group ? urls.filter((u) => routeGroup(u) === group) : urls;
}
