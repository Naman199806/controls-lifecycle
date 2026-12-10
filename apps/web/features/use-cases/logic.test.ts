import { test } from "node:test";
import assert from "node:assert/strict";
import { existsSync, readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { BENCHMARKS, benchmark } from "./benchmarks";
import {
  DEMO_LABEL, FILLER_COST_PER_HOUR, OEE_AFTER, OEE_BEFORE, PLANNED_HOURS_PER_DAY, RETROFIT_COST, USE_CASES,
  checkCitations, oeeGain, findUseCase, numbersFor,
} from "./logic";
import { seedDb } from "../plants/mock-db";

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

test("dollars follow the filler's downtime cost setting in the plant mock", () => {
  const filler = seedDb().machines.find((m) => m.id === "mach-filler");
  assert.equal(filler?.downtime_cost_per_hour, FILLER_COST_PER_HOUR);
  const night = Object.fromEntries(numbersFor("night-shift-filler-stop").map((n) => [n.key, n.value]));
  assert.equal(night.minutes_with, "18 min");
  assert.equal(night.minutes_saved, "117 min");
  assert.equal(night.dollars_saved, "$9,360");
  const enbt = Object.fromEntries(numbersFor("discontinued-ethernet-bridge").map((n) => [n.key, n.value]));
  assert.equal(enbt.exposure_dollars, "$38,400");
  assert.equal(Object.fromEntries(numbersFor("night-shift-filler-stop", 12000).map((n) => [n.key, n.value])).dollars_saved, "$23,400");
});

test("retrofit: +3.1 OEE points over 10 production days each side, with payback", () => {
  assert.equal(OEE_BEFORE.length, 10);
  assert.equal(OEE_AFTER.length, 10);
  assert.equal(oeeGain(OEE_BEFORE, OEE_AFTER), 3.1);
  assert.throws(() => oeeGain([], [1]));
  const r = Object.fromEntries(numbersFor("retrofit-proves-itself").map((n) => [n.key, n.value]));
  assert.equal(r.oee_gain_points, "+3.1 points");
  const days = RETROFIT_COST / (0.031 * PLANNED_HOURS_PER_DAY * FILLER_COST_PER_HOUR);
  assert.equal(r.payback_days, `${days.toFixed(1)} production days`);
  assert.equal(r.payback_days, "6.0 production days");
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
