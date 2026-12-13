import assert from "node:assert/strict";
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join } from "node:path";
import { test } from "node:test";
import { GLOSSARY, GLOSSARY_KEYS, whatToDo } from "./glossary";

function sources(dir: string, out: string[] = []): string[] {
  for (const n of readdirSync(dir)) {
    if (n === "node_modules" || n === ".next") continue;
    const p = join(dir, n);
    if (statSync(p).isDirectory()) sources(p, out);
    else if (p.endsWith(".tsx") && !p.endsWith("explain.tsx")) out.push(p);
  }
  return out;
}
const used = new Set<string>();
for (const dir of ["features", "components", "app"])
  for (const f of sources(join(process.cwd(), dir)))
    for (const m of readFileSync(f, "utf8").matchAll(/<Explain term="(\w+)"/g)) used.add(m[1]);

test("every glossary key is used on a page", () => {
  for (const k of GLOSSARY_KEYS) assert.ok(used.has(k), `glossary key ${k} is not used by any <Explain>`);
});
test("every Explain term has a glossary entry", () => {
  for (const k of used) assert.ok(k in GLOSSARY, `<Explain term="${k}"> has no glossary entry`);
});
test("entries are complete and cite a rule", () => {
  for (const k of GLOSSARY_KEYS) {
    const e = GLOSSARY[k];
    assert.ok(e.plain.length > 10 && e.how.length > 5, k);
    assert.match(e.source, /^rules\.(kpi|impact)/, k);
  }
});
test("KPI terms shown on the KPI pages have entries", () => {
  for (const k of ["oee", "availability", "performance", "quality", "mttr", "mtbf", "recovered", "repeat_stop", "baseline", "pilot_window"])
    assert.ok(k in GLOSSARY, k);
});
test("whatToDo only speaks when worse than baseline", () => {
  assert.equal(whatToDo("oee", 0.7, 0.6), null);
  assert.equal(whatToDo("oee", null, 0.6), null);
  assert.match(whatToDo("oee", 0.5, 0.6, "Jams on Capper 2")!, /Capper 2/);
  assert.ok(whatToDo("mttr", 40, 30));
  assert.equal(whatToDo("mttr", 20, 30), null);
});
