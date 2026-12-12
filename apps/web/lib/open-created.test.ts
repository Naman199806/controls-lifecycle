import assert from "node:assert/strict";
import { test } from "node:test";
import { safeCreatedHref } from "./open-created";

test("same-origin paths pass", () => {
  assert.equal(safeCreatedHref("/incidents/inc-1"), "/incidents/inc-1");
  assert.equal(safeCreatedHref("/oem/publications/x?y=1"), "/oem/publications/x?y=1");
});
test("other origins and protocol-relative urls are refused", () => {
  for (const h of ["https://evil.example/", "//evil.example", "/\\evil.example", "javascript:alert(1)", "incidents/1", ""]) {
    assert.equal(safeCreatedHref(h), null, h);
  }
});
