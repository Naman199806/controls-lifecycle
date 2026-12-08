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

/** Seeds for the crawl. Live mode (LIVE_API=1) has no mock ids: static routes only, links do the rest. */
export function seedUrls(live = process.env.LIVE_API === "1"): string[] {
  const routes = live ? appRoutes().filter((r) => !r.includes("[")) : appRoutes();
  return routes.map(seedUrl).filter((u): u is string => !!u);
}
