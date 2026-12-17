// Brief 245: first-load JS (gzip bytes) per app route, read from a production build in .next.
// Usage: node scripts/first-load.mjs [--json] [route ...]   (default: the measured routes in docs/perf.md)
import fs from "node:fs";
import path from "node:path";
import vm from "node:vm";
import zlib from "node:zlib";
import { fileURLToPath } from "node:url";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const next = path.join(root, ".next");
export const MEASURED = ["/", "/me", "/my-lines", "/plant/[id]", "/lines/[id]", "/tickets", "/lines/[id]/kpis", "/work-orders"];

const gz = new Map();
function size(file) {
  if (!gz.has(file)) gz.set(file, zlib.gzipSync(fs.readFileSync(path.join(next, file))).length);
  return gz.get(file);
}

function manifestFor(route) {
  const dir = route === "/" ? "" : route;
  const file = path.join(next, "server/app", dir, "page_client-reference-manifest.js");
  if (!fs.existsSync(file)) return null;
  const ctx = { globalThis: {} };
  ctx.globalThis = ctx;
  vm.createContext(ctx);
  vm.runInContext(fs.readFileSync(file, "utf8"), ctx);
  return Object.values(ctx.__RSC_MANIFEST)[0];
}

export function firstLoad(route) {
  const m = manifestFor(route);
  if (!m) return null;
  const bm = JSON.parse(fs.readFileSync(path.join(next, "build-manifest.json"), "utf8"));
  const files = new Set([...bm.polyfillFiles, ...bm.rootMainFiles]);
  const segs = route === "/" ? [] : route.split("/").filter(Boolean);
  const wanted = new Set(["[project]/app/layout", `[project]/app${route === "/" ? "" : route}/page`]);
  for (let i = 1; i <= segs.length; i++) wanted.add(`[project]/app/${segs.slice(0, i).join("/")}/layout`);
  for (const [k, v] of Object.entries(m.entryJSFiles)) if (wanted.has(k)) v.forEach((f) => files.add(f));
  let total = 0;
  for (const f of files) if (f.endsWith(".js") && fs.existsSync(path.join(next, f))) total += size(f);
  return { bytes: total, chunks: files.size };
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  const args = process.argv.slice(2).filter((a) => !a.startsWith("--"));
  const out = {};
  for (const r of args.length ? args : MEASURED) out[r] = firstLoad(r);
  if (process.argv.includes("--json")) console.log(JSON.stringify(out, null, 2));
  else for (const [r, v] of Object.entries(out)) console.log(r.padEnd(22), v ? `${(v.bytes / 1024).toFixed(1)} kB gzip, ${v.chunks} chunks` : "not found");
}

// --modules <route>: top source files in a route's first-load chunks (needs a build made with ANALYZE=1).
if (process.argv[1] === fileURLToPath(import.meta.url) && process.argv.includes("--modules")) {
  const route = process.argv[process.argv.indexOf("--modules") + 1] ?? "/";
  const m = manifestFor(route);
  const bm = JSON.parse(fs.readFileSync(path.join(next, "build-manifest.json"), "utf8"));
  const segs = route === "/" ? [] : route.split("/").filter(Boolean);
  const wanted = new Set(["[project]/app/layout", `[project]/app${route === "/" ? "" : route}/page`]);
  for (let i = 1; i <= segs.length; i++) wanted.add(`[project]/app/${segs.slice(0, i).join("/")}/layout`);
  const files = new Set(bm.rootMainFiles);
  for (const [k, v] of Object.entries(m.entryJSFiles)) if (wanted.has(k)) v.forEach((f) => files.add(f));
  const by = new Map();
  for (const f of files) {
    const mu = /sourceMappingURL=(\S+)/.exec(fs.readFileSync(path.join(next, f), "utf8").slice(-200))?.[1];
    const mp = mu ? path.join(next, path.dirname(f), mu) : "";
    if (!mp || !fs.existsSync(mp)) continue;
    const map = JSON.parse(fs.readFileSync(mp, "utf8"));
    const sections = map.sections ?? [map];
    for (const s of sections) (s.map ?? s).sources?.forEach((src, i) => {
      const len = ((s.map ?? s).sourcesContent?.[i] ?? "").length;
      const key = src.replace(/^.*?(node_modules\/(?:@[^/]+\/)?[^/]+|(?:app|features|components|lib)\/)/, (_, g) => g.startsWith("node_modules") ? g : src.slice(src.indexOf(g)).split("/").slice(0, 2).join("/"));
      by.set(key, (by.get(key) ?? 0) + len);
    });
  }
  [...by].sort((a, b) => b[1] - a[1]).slice(0, Number(process.env.TOP ?? 40)).forEach(([k, v]) => console.log(String((v / 1024).toFixed(0)).padStart(6), "kB src", k));
}
