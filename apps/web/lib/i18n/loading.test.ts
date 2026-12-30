/** Brief 348: only the chosen language is loaded. English is bundled and stays the fallback; Spanish is one file, asked
 *  for only when it is wanted, kept by the offline worker. Tests run in file order: the Spanish words arrive half way. */
import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { test } from "node:test";
import { EARLY_SPANISH } from "./early";
import { currentLocale, shownLocale } from "./current-locale";
import { ES_URL, loadSpanish, spanishReady } from "./es-words";
import { translate } from "./index";
import { shellCatalogs } from "./shell-catalog";

const WEB = join(import.meta.dirname, "..", "..");
const read = (...p: string[]) => readFileSync(join(WEB, ...p), "utf8");

/** Runs the inline head script against a pretend browser and returns the addresses it asked for. */
function early(stored: string | null, browser: string): string[] {
  const asked: string[] = [];
  const win: Record<string, unknown> = {};
  new Function("window", "localStorage", "navigator", "fetch", EARLY_SPANISH)(
    win, { getItem: () => stored }, { language: browser },
    (url: string) => { asked.push(url); return Promise.resolve({ ok: true, json: () => Promise.resolve({}) }); });
  return asked;
}

test("the head script asks for Spanish only for a Spanish reader", () => {
  assert.deepEqual(early("es", "en-US"), [ES_URL]);
  assert.deepEqual(early(null, "es-MX"), [ES_URL]);
  assert.deepEqual(early("xx", "ES_us"), [ES_URL]);
  assert.deepEqual(early("en", "es-MX"), []);
  assert.deepEqual(early(null, "de-DE"), []);
});

test("nothing that every page imports carries the Spanish words", () => {
  for (const f of ["index.ts", "shell-catalog.ts", "shell.ts", "current-locale.ts", "use-locale.ts", "es-words.ts", "locale.ts", "nav-label.ts", "early.ts"]) {
    assert.ok(!/(from|import\()\s*"[^"]*(es\.json|\/all)"/.test(read("lib", "i18n", f)), `${f} bundles Spanish`);
  }
});

test("before the words arrive, and when they cannot be fetched, Spanish readers see English, never a key", async () => {
  const store = { "rl.locale": "es" } as Record<string, string>;
  (globalThis as { window?: unknown }).window = { localStorage: { getItem: (k: string) => store[k] ?? null }, navigator: { language: "en-US" } };
  assert.equal(currentLocale(), "es");
  assert.equal(shownLocale(), "en");
  assert.equal(translate("es", "floor.start_work"), "Start work");
  assert.equal(Object.keys(shellCatalogs.es).length, 0);
  await assert.rejects(loadSpanish(() => Promise.reject(new Error("offline"))));
  assert.equal(spanishReady(), false);
});

test("a later try gets them, for the screens and the shell, and the shown language follows", async () => {
  const { spanish } = await import("./words-es");
  let fetches = 0;
  const get = () => { fetches++; return Promise.resolve(spanish); };
  await Promise.all([loadSpanish(get), loadSpanish(get)]);
  await loadSpanish(get);
  assert.equal(fetches, 1);
  assert.equal(shownLocale(), "es");
  assert.equal(translate("es", "floor.start_work"), "Iniciar trabajo");
  assert.ok(Object.keys(shellCatalogs.es).length > 10);
});

test("the file served to browsers is every Spanish catalog, and the offline worker keeps it", () => {
  const route = read("app", "(files)", "i18n", "es.json", "route.ts");
  assert.match(route, /words-es/);
<<<<<<< HEAD
<<<<<<< HEAD
  for (const f of ["lib/i18n/es.json", "messages/es.json", "messages/connect/es.json", "messages/kpilive/es.json", "messages/machinetest/es.json", "messages/apikeys/es.json", "messages/source/es.json", "messages/shell/es.json", "messages/settingsnav/es.json", "messages/rawkept/es.json"]) assert.ok(read("lib", "i18n", "words-es.ts").includes(f.replace("lib/i18n/", "./").replace(/^messages/, "../../messages")), f);
=======
  for (const f of ["lib/i18n/es.json", "messages/es.json", "messages/connect/es.json", "messages/kpilive/es.json", "messages/machinetest/es.json", "messages/identity/es.json", "messages/apikeys/es.json", "messages/source/es.json", "messages/shell/es.json", "messages/settingsnav/es.json"]) assert.ok(read("lib", "i18n", "words-es.ts").includes(f.replace("lib/i18n/", "./").replace(/^messages/, "../../messages")), f);
>>>>>>> origin/Naman199806/377-The-PLC-says-who-it-is
=======
  for (const f of ["lib/i18n/es.json", "messages/es.json", "messages/connect/es.json", "messages/kpilive/es.json", "messages/machinetest/es.json", "messages/apikeys/es.json", "messages/source/es.json", "messages/shell/es.json", "messages/settingsnav/es.json", "messages/beforevisit/es.json"]) assert.ok(read("lib", "i18n", "words-es.ts").includes(f.replace("lib/i18n/", "./").replace(/^messages/, "../../messages")), f);
>>>>>>> origin/Naman199806/378-Know-before-you-go
  const sw = read("public", "sw.js");
  assert.ok(sw.includes(`const SPANISH = "${ES_URL}"`));
  assert.match(sw, /PRECACHE = \[[^\]]*SPANISH/);
  assert.match(read("proxy.ts"), /matcher: \[[^\]]*i18n\//);
});

test("words kept in their own file are asked for with their own hook", () => {
  // `useT` does not know them: the page would show "kpilive.question" instead of the sentence
<<<<<<< HEAD
<<<<<<< HEAD
  const own = ["connect", "kpilive", "machinetest", "apikeys", "source", "settingsnav", "rawkept"].flatMap((d) => Object.keys(JSON.parse(readFileSync(join(WEB, `messages/${d}/en.json`), "utf8"))));
=======
  const own = ["connect", "kpilive", "machinetest", "identity", "apikeys", "source", "settingsnav"].flatMap((d) => Object.keys(JSON.parse(readFileSync(join(WEB, `messages/${d}/en.json`), "utf8"))));
>>>>>>> origin/Naman199806/377-The-PLC-says-who-it-is
=======
  const own = ["connect", "kpilive", "machinetest", "apikeys", "source", "settingsnav", "beforevisit"].flatMap((d) => Object.keys(JSON.parse(readFileSync(join(WEB, `messages/${d}/en.json`), "utf8"))));
>>>>>>> origin/Naman199806/378-Know-before-you-go
  const prefixes = [...new Set(own.map((k) => k.split(".")[0]))];
  const asks = new RegExp(`\\bt\\([\`"](${prefixes.join("|")})\\.`);
  const files = ["app", "features", "components"].flatMap((d) => readdirSync(join(WEB, d), { recursive: true, encoding: "utf8" })
    .filter((f) => f.endsWith(".tsx")).map((f) => join(WEB, d, f)));
  const wrong = files.filter((f) => { const s = readFileSync(f, "utf8"); return asks.test(s) && /\buseT\(\)/.test(s); });
  assert.deepEqual(wrong, []);
});
