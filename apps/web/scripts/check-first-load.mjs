// Brief 245 guard: fails when a measured route's first-load JS (gzip) grows more than 5% over docs/perf.md (10% until brief 348).
// Run after `next build`:  node scripts/check-first-load.mjs   (add --write to print the table for docs/perf.md)
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { firstLoad, MEASURED } from "./first-load.mjs";

const doc = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../../../docs/perf.md");
const block = /<!-- first-load:start -->\s*```json\s*([\s\S]*?)```\s*<!-- first-load:end -->/.exec(fs.readFileSync(doc, "utf8"));
if (!block) { console.error("docs/perf.md has no first-load block"); process.exit(2); }
const budget = JSON.parse(block[1]); // { route: kB gzip }
const GROWTH = 1.05;
const now = Object.fromEntries(MEASURED.map((r) => [r, firstLoad(r)]));
if (process.argv.includes("--write")) {
  console.log(JSON.stringify(Object.fromEntries(MEASURED.map((r) => [r, Math.round((now[r]?.bytes ?? 0) / 102.4) / 10])), null, 2));
  process.exit(0);
}
let bad = 0;
for (const r of MEASURED) {
  const kb = (now[r]?.bytes ?? NaN) / 1024;
  const limit = budget[r] * GROWTH;
  const ok = kb <= limit;
  if (!ok) bad++;
  console.log(`${ok ? "ok  " : "FAIL"} ${r.padEnd(20)} ${kb.toFixed(1)} kB gzip (docs/perf.md ${budget[r]} kB, limit ${limit.toFixed(1)})`);
}
if (bad) {
  console.error(`\n${bad} route(s) grew more than 5% over docs/perf.md. Lazy-load what is not on screen at first paint, or, if the growth is deliberate, update docs/perf.md in the same PR.`);
  process.exit(1);
}
