/** Brief 324: bare pages mark the body, instead of a :has rule that restyled the shell on every style write. */
import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { test } from "node:test";
import { markBare } from "./bare-mark";

test("the body stays marked while any bare page is on screen", () => {
  const set = new Set<string>();
  const body = { setAttribute: (k: string) => void set.add(k), removeAttribute: (k: string) => void set.delete(k) };
  const one = markBare(body), two = markBare(body);
  one();
  assert.ok(set.has("data-bare"));
  two();
  assert.deepEqual([...set], ["data-bare-seen"]);
});

test("every bare page marks the body", () => {
  const files = (dir: string): string[] => readdirSync(dir, { withFileTypes: true }).flatMap((e) =>
    e.isDirectory() ? files(join(dir, e.name)) : e.name.endsWith(".tsx") ? [join(dir, e.name)] : []);
  let pages = 0;
  for (const f of ["app", "features", "components"].flatMap(files)) {
    const text = readFileSync(f, "utf8");
    const elements = text.match(/<(main|div)\b[^<]*?\sdata-bare-page\b/g)?.length ?? 0;
    const marks = text.match(/<BarePage \/>/g)?.length ?? 0;
    assert.equal(marks, elements, f);
    pages += elements;
  }
  assert.ok(pages > 20);
});

test("no rule watches style attributes through :has", () => {
  assert.doesNotMatch(readFileSync("app/globals.css", "utf8"), /:has\([^{]*\[style/);
});
