/**
 * Test helper: every page route in `app/`, read from the file system, so the nav tests cover routes added
 * later without anyone updating a list. Node only (tests); never imported by the app.
 */
import { readdirSync, statSync } from "node:fs";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

const APP = fileURLToPath(new URL("../../app", import.meta.url));

/** "/lines/[id]/sops/[sopId]" style patterns, one per page.tsx. */
export function appRoutes(dir = APP, prefix = ""): string[] {
  const out: string[] = [];
  for (const name of readdirSync(dir)) {
    const full = join(dir, name);
    if (statSync(full).isDirectory()) {
      if (name.startsWith("(") || name.startsWith("_")) continue;
      out.push(...appRoutes(full, `${prefix}/${name}`));
    } else if (name === "page.tsx") {
      out.push(prefix || "/");
    }
  }
  return out.sort();
}

/** A concrete path for a pattern: every [param] becomes "x1". */
export function sample(pattern: string, value = "x1"): string {
  return pattern.replace(/\[[^\]]+\]/g, value);
}
