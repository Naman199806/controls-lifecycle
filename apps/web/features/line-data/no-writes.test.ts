import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { test } from "node:test";

/** Brief 199: nothing on this page can write to a plant system. The only calls are to our own /connections API
 *  (set up the source and its signal map, read health); no tag-write, publish or command call exists. */
const dir = fileURLToPath(new URL(".", import.meta.url));
const sources = readdirSync(dir).filter((f) => /\.(ts|tsx)$/.test(f) && !f.endsWith(".test.ts"))
  .map((f) => [f, readFileSync(join(dir, f), "utf8")] as const);

test("no plant write vocabulary in the line-data feature", () => {
  assert.ok(sources.length >= 3);
  for (const [f, text] of sources) {
    assert.doesNotMatch(text, /write_?value|writeTag|write_attribute|call_?method|\bpublish\w*\(|setpoint|\.delete\(/i, f);
  }
});

test("the only API writes are saving the signal map and adding a source", () => {
  const api = sources.find(([f]) => f === "api.ts")![1];
  const verbs = [...api.matchAll(/\bapi\.(post|put|patch|delete)\b/g)];
  assert.equal(verbs.length, 0, "line-data/api.ts goes through features/connections/api only");
  assert.match(api, /from "@\/features\/connections\/api"/);
});
