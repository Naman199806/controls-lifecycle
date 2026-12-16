import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { assess, type Facts } from "./rule";

const vectors = JSON.parse(readFileSync(new URL("./vectors.json", import.meta.url), "utf-8")) as { name: string; in: Facts; health: string | null; reason: string }[];

test("the demo's health rule matches the server's on the shared vectors", () => {
  for (const v of vectors) assert.deepEqual(assess(v.in), { health: v.health, reason: v.reason }, v.name);
});
