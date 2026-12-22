/** Brief 319: the Spanish review sheet in docs matches the catalogs, so a reviewer never reads old wording. */
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { test } from "node:test";
import { catalogs } from "../../lib/i18n/index";
import { finder, NOT_REVIEWED, reviewSheet } from "./glossary-export";

const WEB = join(import.meta.dirname, "..", "..");
const SHEET = join(WEB, "..", "..", "docs", "spanish-review.csv");
const lines = (csv: string) => csv.replace(/\r\n/g, "\n").trim().split("\n");
/** Key, English and Spanish of each row; where a message is used may move without the words changing. */
const words = (csv: string) => lines(csv).map((l) => l.split('","').slice(0, 3).join('","'));

test("where a message is used: by name, by plural base, or built from a prefix", () => {
  const files: [string, string][] = [["a.tsx", 't("x.one_thing")'], ["b.tsx", 't("x.count", { n })'], ["c.tsx", "t(`x.role_${r}`)"]];
  const usedIn = finder(files);
  assert.deepEqual(usedIn("x.one_thing"), ["a.tsx"]);
  assert.deepEqual(usedIn("x.count_other"), ["b.tsx"]);
  assert.deepEqual(usedIn("x.role_maintenance"), ["c.tsx"]);
});

test("the sheet has every message once, marked not yet reviewed, and quotes commas and quotes", () => {
  const out = lines(reviewSheet(WEB));
  assert.equal(out.length, Object.keys(catalogs.en).length + 1);
  assert.ok(out.slice(1).every((l) => l.endsWith(`"${NOT_REVIEWED}"`)));
  assert.ok(out.some((l) => l.startsWith('"stops.title","Stops that need a reason","Paros que necesitan un motivo","features/stop-reasons/')));
});

test("docs/spanish-review.csv is up to date", () => {
  assert.deepEqual(words(readFileSync(SHEET, "utf8")), words(reviewSheet(WEB)), "run: cd apps/web && npm run export:spanish");
});
