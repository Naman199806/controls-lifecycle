// Brief 269: balance Playwright shards by how long each TEST takes, not by count (the crawl specs are a few cases
// that take minutes). Usage: node scripts/shard-files.mjs <shard> <total> <out-file> [--project mock]
// Writes a --test-list file for that shard. Seconds per test come from shard-weights.json (refresh it from a
// flake-hunt run: scripts/flake-report.mjs --weights shard-weights.json); a test with no entry weighs 1 s.
import { execFileSync } from "node:child_process";
import { existsSync, readFileSync, writeFileSync } from "node:fs";

const [shard, total, out] = [Number(process.argv[2]), Number(process.argv[3]), process.argv[4]];
const project = process.argv.includes("--project") ? process.argv[process.argv.indexOf("--project") + 1] : "mock";
const listing = JSON.parse(
  execFileSync("npx", ["playwright", "test", "--list", `--project=${project}`, "--reporter=json"], { encoding: "utf8", shell: true, maxBuffer: 1 << 28, stdio: ["ignore", "pipe", "ignore"] }),
);
const keys = [];
// Top-level suites are the files themselves: drop that level from the title path.
for (const file of listing.suites) (function visit(s, trail) {
  for (const spec of s.specs ?? []) keys.push([spec.file, ...trail, spec.title].join(" > "));
  for (const c of s.suites ?? []) visit(c, [...trail, c.title]);
})(file, []);

const weights = existsSync("shard-weights.json") ? JSON.parse(readFileSync("shard-weights.json", "utf8")) : {};
const items = keys.map((k) => ({ k, w: weights[k] ?? 1 })).sort((a, b) => b.w - a.w || a.k.localeCompare(b.k));
const bins = Array.from({ length: total }, () => ({ w: 0, keys: [] }));
for (const it of items) { const bin = bins.reduce((m, b) => (b.w < m.w ? b : m)); bin.w += it.w; bin.keys.push(it.k); }
const mine = bins[shard - 1];
console.error(`shard ${shard}/${total}: ${mine.keys.length} tests, weight ${mine.w.toFixed(0)} s (all shards: ${bins.map((b) => b.w.toFixed(0)).join(", ")})`);
writeFileSync(out, mine.keys.join("\n") + "\n");

// Round trip: a title the --test-list format cannot parse (it uses " > " as a separator; "->" breaks it) would be
// dropped silently. Never let a test go missing: list the shard back and compare.
const back = JSON.parse(
  execFileSync("npx", ["playwright", "test", "--list", `--project=${project}`, "--test-list", out, "--reporter=json"], { encoding: "utf8", shell: true, maxBuffer: 1 << 28, stdio: ["ignore", "pipe", "ignore"] }),
);
let found = 0;
(function count(s) { found += (s.specs ?? []).length; for (const c of s.suites ?? []) count(c); })({ suites: back.suites });
if (found !== mine.keys.length) { console.error(`shard ${shard}: ${mine.keys.length} tests chosen but ${found} listed back. Avoid '->' and similar in test titles.`); process.exit(1); }
