// Writes docs/spanish-review.csv (brief 319) from the message catalogs.
import { writeFileSync } from "node:fs";
import { join } from "node:path";
import { reviewSheet } from "../features/floor-mode/glossary-export.ts";

const web = join(import.meta.dirname, "..");
const out = join(web, "..", "..", "docs", "spanish-review.csv");
writeFileSync(out, reviewSheet(web), "utf8");
console.log(`wrote ${out}`);
