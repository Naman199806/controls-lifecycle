/** The Spanish review sheet (brief 319): every screen message with its English, its Spanish and the files that use it,
 *  as one CSV a Spanish-speaking technician can open and mark up. Node only (reads the source); run by
 *  `npm run export:spanish`. Nothing here is shown on screen. */
import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { catalogs } from "../../lib/i18n/index";

export const NOT_REVIEWED = "not yet reviewed by a person";
const DIRS = ["app", "components", "features", "lib"];

function sources(web: string, dir: string): [string, string][] {
  return readdirSync(join(web, dir), { withFileTypes: true }).flatMap((e) => {
    const rel = `${dir}/${e.name}`;
    if (e.isDirectory()) return sources(web, rel);
    return /\.tsx?$/.test(e.name) && !/\.(test|d)\.tsx?$/.test(e.name) && e.name !== "glossary-export.ts"
      ? [[rel, readFileSync(join(web, rel), "utf8")] as [string, string]] : [];
  });
}

/** Menu names are looked up by their English text (lib/i18n/nav-label), so this file is where they are used. */
const MENU = "components/shell/nav-items.ts";

/** A key is used by a file that names it (plurals by their base name), or that builds it: `prefix.${value}`. */
export function finder(files: [string, string][]): (key: string) => string[] {
  const read = files.map(([path, src]) => ({
    path,
    named: new Set([...src.matchAll(/"([a-z_]+\.[\w.]+)"/g)].map((m) => m[1])),
    built: [...src.matchAll(/`([a-z_]+\.[\w.]*)\$\{/g)].map((m) => m[1]),
  }));
  return (key) => {
    if (key.startsWith("nav.")) return [MENU];
    const base = key.replace(/_(one|other)$/, "");
    return read.filter((f) => f.named.has(key) || f.named.has(base) || f.built.some((p) => key.startsWith(p))).map((f) => f.path).sort();
  };
}

const cell = (s: string) => `"${s.replaceAll('"', '""')}"`;

export function reviewSheet(web: string): string {
  const usedIn = finder(DIRS.flatMap((d) => sources(web, d)));
  const rows = Object.keys(catalogs.en).sort().map((key) =>
    [key, catalogs.en[key], catalogs.es[key] ?? "", usedIn(key).join("; "), NOT_REVIEWED].map(cell).join(","));
  // The byte-order mark makes spreadsheet programs read the accents correctly.
  return `\uFEFF${["Key", "English", "Spanish", "Where it is used", "Review"].map(cell).join(",")}\n${rows.join("\n")}\n`;
}
