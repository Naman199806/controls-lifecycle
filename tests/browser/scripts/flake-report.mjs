// Brief 269: read Playwright JSON reports (one per shard) from a --repeat-each run and list every test that failed at
// least once, with how often. Usage: node scripts/flake-report.mjs <dir-with-json> [--weights shard-weights.json] [> summary.md]
// --weights also writes the seconds each test takes, which scripts/shard-files.mjs uses to balance shards.
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join } from "node:path";

const dir = process.argv[2] ?? ".";
const wIdx = process.argv.indexOf("--weights");
const weightsOut = wIdx > 0 ? process.argv[wIdx + 1] : null;
const testMs = new Map();   // "file > describe > title" -> [total ms, runs]
const files = [];
(function walk(d) { for (const n of readdirSync(d)) { const p = join(d, n); statSync(p).isDirectory() ? walk(p) : n.endsWith(".json") && files.push(p); } })(dir);

const tests = new Map();
function visit(suite, trail) {
  const here = suite.title ? [...trail, suite.title] : trail;
  for (const spec of suite.specs ?? []) {
    for (const t of spec.tests ?? []) {
      const key = `${spec.file} › ${[...here.slice(1), spec.title].join(" › ")} [${t.projectName}]`;
      const row = tests.get(key) ?? { runs: 0, failed: 0, error: "" };
      for (const r of t.results ?? []) {
        row.runs++;
        const wk = [spec.file, ...here.slice(1), spec.title].join(" > ");
        const fm = testMs.get(wk) ?? [0, 0];
        fm[0] += r.duration ?? 0; fm[1]++;
        testMs.set(wk, fm);
        if (r.status !== "passed" && r.status !== "skipped") {
          row.failed++;
          row.error ||= (r.error?.message ?? "").replace(/\u001b\[[0-9;]*m/g, "").split("\n").find((l) => l.trim()) ?? "";
        }
      }
      tests.set(key, row);
    }
  }
  for (const s of suite.suites ?? []) visit(s, here);
}
for (const f of files) { try { for (const s of JSON.parse(readFileSync(f, "utf8")).suites ?? []) visit(s, []); } catch { /* not a report */ } }

if (weightsOut) {
  const w = {};
  for (const [k, [ms, n]] of testMs) w[k] = Math.round(ms / n / 100) / 10;
  (await import("node:fs")).writeFileSync(weightsOut, JSON.stringify(w, null, 2) + "\n");
}

const bad = [...tests].filter(([, r]) => r.failed > 0).sort((a, b) => b[1].failed - a[1].failed);
console.log(`### Flake hunt: ${[...tests.values()].reduce((n, r) => n + r.runs, 0)} runs of ${tests.size} tests, ${bad.length} failed at least once\n`);
if (bad.length) {
  console.log("| Failed | Test | First error |\n|---|---|---|");
  for (const [k, r] of bad) console.log(`| ${r.failed}/${r.runs} | ${k.replace(/\|/g, "\\|")} | ${r.error.slice(0, 140).replace(/\|/g, "\\|")} |`);
}
