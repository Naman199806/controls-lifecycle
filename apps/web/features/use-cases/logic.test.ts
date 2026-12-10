import { test } from "node:test";
import assert from "node:assert/strict";
import { existsSync, readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { BENCHMARKS, benchmark } from "./benchmarks";
import { DEMO_LABEL, STORY_COST_PER_HOUR, USE_CASES, checkCitations, findUseCase, numbersFor } from "./logic";
import { PLANT } from "../../lib/mock/story";

const REPO = new URL("../../../../", import.meta.url);
const APP = new URL("apps/web/app/", REPO);

/** Minimal reader for data/benchmarks/sources.yml (flat list of scalar mappings). */
function readSourcesYml(): Record<string, string>[] {
  const text = readFileSync(fileURLToPath(new URL("data/benchmarks/sources.yml", REPO)), "utf8");
  const rows: Record<string, string>[] = [];
  for (const line of text.split(/\r?\n/)) {
    const m = /^ {2}- (\w+): (.*)$/.exec(line) ?? /^ {4}(\w+): (.*)$/.exec(line);
    if (!m) continue;
    if (line.startsWith("  - ")) rows.push({});
    rows[rows.length - 1][m[1]] = m[2].replace(/^"(.*)"$/, "$1");
  }
  return rows;
}

test("benchmarks.ts mirrors data/benchmarks/sources.yml field for field", () => {
  const yml = readSourcesYml();
  assert.equal(yml.length, BENCHMARKS.length);
  for (const row of yml) {
    const b = benchmark(row.id);
    for (const f of ["figure", "industry", "publisher", "title", "url", "accessed"] as const) assert.equal(b[f], row[f], `${row.id}.${f}`);
    assert.equal(String(b.year), row.year, `${row.id}.year`);
  }
});

test("five stories, each citing existing sources that fit a bottling line", () => {
  assert.equal(USE_CASES.length, 5);
  for (const u of USE_CASES) {
    checkCitations(u);
    assert.ok(u.sources.length > 0, u.id);
    assert.ok(!u.sources.includes("siemens-tcod-2024-automotive"), u.id);
  }
  const bad = { ...USE_CASES[0], sources: ["siemens-tcod-2024-automotive"] };
  assert.throws(() => checkCitations(bad), /industry/);
  assert.equal(findUseCase("nope"), undefined);
});

test("every number carries a source: a public benchmark or the demo label", () => {
  assert.equal(DEMO_LABEL, "demo scenario on sample data");
  for (const u of USE_CASES) {
    const ns = numbersFor(u.id);
    assert.ok(ns.length > 0, u.id);
    for (const n of ns) if (n.source.kind === "benchmark") benchmark(n.source.id);
  }
  assert.throws(() => numbersFor("nope"));
});

test("dollars follow the story plant's own cost of downtime", () => {
  assert.equal(STORY_COST_PER_HOUR, 21_600);
  const night = Object.fromEntries(numbersFor("night-shift-filler-stop").map((n) => [n.key, n.value]));
  assert.equal(night.minutes_with, "45 min");
  assert.equal(night.minutes_before, "102.5 min");
  assert.equal(night.minutes_saved, "57.5 min");
  assert.equal(night.dollars_saved, "$20,700");
  const enbt = Object.fromEntries(numbersFor("discontinued-ethernet-bridge").map((n) => [n.key, n.value]));
  assert.equal(enbt.exposure_dollars, "$172,800");
  assert.equal(Object.fromEntries(numbersFor("night-shift-filler-stop", 12000).map((n) => [n.key, n.value])).dollars_saved, "$11,500");
});

test("retrofit: head 4 torque faults before and after the clutch swap, from the work orders", () => {
  const r = Object.fromEntries(numbersFor("retrofit-proves-itself").map((n) => [n.key, n.value]));
  assert.equal(r.head4_before, "3 stops, 230 min");
  assert.equal(r.head4_after, "0 stops");
  assert.equal(r.downtime_cost_before, "$82,800");
  assert.equal(r.part_cost, "$310");
});

test("every story happens on the one demo line, with a date", () => {
  for (const u of USE_CASES) assert.match(u.situation, new RegExp(`^[A-Z][a-z]{2} \\d{1,2}, 2027, ${PLANT.label}\\. `), u.id);
});

test("every walkthrough step deep-links to a real app route", () => {
  for (const u of USE_CASES) {
    assert.ok(u.steps.length >= 3, u.id);
    for (const s of u.steps) {
      const path = s.href.split("?")[0].replace(/^\//, "");
      const segs = path ? path.split("/") : [];
      // /lines/line-a1/kpis -> app/lines/[id]/kpis/page.tsx ; /machines/mach-filler -> app/machines/[id]
      const route = segs.map((seg, i) => (i === 1 && (segs[0] === "lines" || segs[0] === "machines") ? "[id]" : seg));
      const page = new URL([...route, "page.tsx"].join("/"), APP);
      assert.ok(existsSync(fileURLToPath(page)), `${u.id}: ${s.href} has no page`);
    }
  }
});

test("the use-cases pages exist", () => {
  assert.ok(existsSync(fileURLToPath(new URL("use-cases/page.tsx", APP))));
  assert.ok(existsSync(fileURLToPath(new URL("use-cases/[id]/page.tsx", APP))));
});
