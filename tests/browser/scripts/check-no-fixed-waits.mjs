// Brief 269: no new fixed pauses in browser specs. `waitForTimeout` guesses how long something takes; wait for the
// thing itself (expect / expect.poll / toPass, specs/settle.ts). The ratchet may only go down.
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join, relative } from "node:path";

const ALLOWED = {
  // Measurement windows, not waits: the layout-shift window and the hover time a real prefetch has.
  "specs/perf-budget.spec.ts": 2,
};
const root = new URL("..", import.meta.url).pathname.replace(/^\/([A-Za-z]:)/, "$1");
const found = {};
(function walk(dir) {
  for (const name of readdirSync(dir)) {
    if (name === "node_modules" || name === "test-results" || name === "playwright-report") continue;
    const p = join(dir, name);
    if (statSync(p).isDirectory()) { walk(p); continue; }
    if (!/\.ts$/.test(name)) continue;
    const n = (readFileSync(p, "utf8").match(/\.waitForTimeout\(/g) ?? []).length;
    if (n) found[relative(root, p).replace(/\\/g, "/")] = n;
  }
})(root);
const bad = Object.entries(found).filter(([f, n]) => n > (ALLOWED[f] ?? 0));
for (const [f, n] of bad) console.error(`${f}: ${n} waitForTimeout (allowed ${ALLOWED[f] ?? 0}). Wait for a condition instead.`);
if (bad.length) process.exit(1);
console.log("no new fixed waits");
