import { test } from "node:test";
import assert from "node:assert/strict";
import { readDraft } from "./use-draft";

test("readDraft returns the saved value, or the fallback when missing or corrupt", () => {
  const store: Record<string, string> = { "draft:a": JSON.stringify({ note: "typed" }), "draft:bad": "{nope" };
  const s = { getItem: (k: string) => store[k] ?? null };
  assert.deepEqual(readDraft("a", {}, s), { note: "typed" });
  assert.equal(readDraft("missing", "fb", s), "fb");
  assert.equal(readDraft("bad", "fb", s), "fb");
  assert.equal(readDraft("a", "fb", undefined), "fb");
});
