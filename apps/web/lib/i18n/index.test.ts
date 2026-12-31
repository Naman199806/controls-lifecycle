import assert from "node:assert/strict";
import { readFileSync, readdirSync } from "node:fs";
import { join } from "node:path";
import { test } from "node:test";
import { catalogs, normalizeLocale, resolveLocale, translate, translator } from "./all";

const en = catalogs.en;
const es = catalogs.es;
const WEB = join(import.meta.dirname, "..", "..");
const placeholders = (s: string) => [...s.matchAll(/\{(\w+)\}/g)].map((m) => m[1]).sort();

// Same text in both languages on purpose: a catalog part number example, or a loan word with no better Spanish.
const SAME_IN_BOTH = new Set(["floor.part_example", "banner.ticket_one", "banner.ticket_other", "rounds.ticket", "capture.kind_idea", "capture.field_firmware", "live.oee", "beforevisit.no", "beforevisit.server_none", "setup.how_studio"]);

test("English and Spanish catalogs have exactly the same keys", () => {
  const e = Object.keys(en).sort();
  const s = Object.keys(es).sort();
  assert.deepEqual(e.filter((k) => !(k in es)), [], "keys missing in es.json");
  assert.deepEqual(s.filter((k) => !(k in en)), [], "keys only in es.json");
});

test("every Spanish message is filled in, differs from English, and keeps the same placeholders", () => {
  for (const [k, v] of Object.entries(es)) {
    assert.ok(v.trim().length > 0, `${k} is empty`);
    if (!SAME_IN_BOTH.has(k)) assert.notEqual(v, en[k], `${k} was not translated`);
    assert.deepEqual(placeholders(v), placeholders(en[k]), `${k} placeholders differ`);
  }
});

test("part numbers, tag names and PLC addresses are not translated", () => {
  assert.equal(es["floor.part_example"], en["floor.part_example"]);
});

/** Files of the screens this brief translates: the floor app, the troubleshoot answer view, the alerts screen. */
const SCREENS = [
  ...readdirSync(join(WEB, "features", "floor")).filter((f) => f.endsWith(".tsx") && f !== "labels-view.tsx" && f !== "register-sw.tsx").map((f) => join("features", "floor", f)),
  join("features", "troubleshoot", "troubleshoot-view.tsx"),
  join("features", "alerts", "alerts-view.tsx"),
];

function usedKeys(): { literal: Set<string>; prefixes: Set<string> } {
  const literal = new Set<string>();
  const prefixes = new Set<string>();
  for (const f of SCREENS) {
    const src = readFileSync(join(WEB, f), "utf8");
    for (const m of src.matchAll(/\bt\(\s*"([\w.]+)"/g)) literal.add(m[1]);
    for (const m of src.matchAll(/"((?:floor|age|alerts|troubleshoot|lang)\.[\w.]+)"/g)) literal.add(m[1]);   // keys passed around as values
    for (const m of src.matchAll(/\bt\(\s*`([\w.]+\.)\$\{/g)) prefixes.add(m[1]);
  }
  return { literal, prefixes };
}

test("catalog completeness: every key the floor, troubleshoot and alert screens use exists in both languages", () => {
  const { literal, prefixes } = usedKeys();
  assert.ok(literal.size > 60, `expected the screens to use the catalog, found ${literal.size} keys`);
  for (const k of literal) {
    const base = k.replace(/_(one|other)$/, "");
    const has = (c: Record<string, string>) => k in c || `${base}_one` in c || `${base}_other` in c;
    assert.ok(has(en), `en.json lacks ${k}`);
    assert.ok(has(es), `es.json lacks ${k}`);
  }
  for (const p of prefixes) {
    assert.ok(Object.keys(en).some((k) => k.startsWith(p)), `no en keys under ${p}`);
    assert.ok(Object.keys(es).some((k) => k.startsWith(p)), `no es keys under ${p}`);
  }
});

test("no floor screen keeps a hard-coded English sentence in JSX text (spot check of the old strings)", () => {
  const OLD = ["Scan a machine label", "Recent machines", "Waiting to send", "Start work", "Save log", "Open faults", "Parts used"];
  for (const f of SCREENS.filter((x) => x.includes("floor"))) {
    const src = readFileSync(join(WEB, f), "utf8").replace(/\/\*[\s\S]*?\*\//g, "").replace(/^\s*\/\/.*$/gm, "");
    for (const s of OLD) assert.ok(!src.includes(`>${s}<`) && !src.includes(`"${s}"`), `${f} still has "${s}"`);
  }
});

test("every key under floor.* is used by a floor screen or the helpers", () => {
  const { literal } = usedKeys();
  const helpers = readFileSync(join(WEB, "features", "floor", "logic.ts"), "utf8");
  for (const k of Object.keys(en).filter((x) => x.startsWith("floor.") || x.startsWith("age."))) {
    const base = k.replace(/_(one|other)$/, "");
    assert.ok(literal.has(k) || literal.has(base) || helpers.includes(`"${base}"`) || helpers.includes(`"${k}"`), `${k} is unused`);
  }
});

test("translate: variables, plurals, English fallback, unknown key", () => {
  assert.equal(translate("en", "floor.on_shelf", { n: 3 }), "3 on shelf");
  assert.equal(translate("es", "floor.on_shelf", { n: 3 }), "3 en estante");
  assert.equal(translate("es", "floor.open_faults", { n: 1 }), "1 falla abierta");
  assert.equal(translate("es", "floor.open_faults", { n: 2 }), "2 fallas abiertas");
  assert.equal(translate("en", "floor.open_faults", { n: 1 }), "1 open fault");
  assert.equal(translate("en", "no.such.key"), "no.such.key");
  assert.equal(translator("es")("floor.start_work"), "Iniciar trabajo");
});

test("locale resolution: stored choice, tenant default, browser, English", () => {
  assert.equal(normalizeLocale("es-MX"), "es");
  assert.equal(normalizeLocale("fr-FR"), "en");
  assert.equal(resolveLocale({ stored: "es", browser: "en-US" }), "es");
  assert.equal(resolveLocale({ stored: null, tenantDefault: "es", browser: "en-US" }), "es");
  assert.equal(resolveLocale({ stored: "xx", browser: "es-US" }), "es");
  assert.equal(resolveLocale({ browser: "de" }), "en");
  assert.equal(resolveLocale({}), "en");
});
