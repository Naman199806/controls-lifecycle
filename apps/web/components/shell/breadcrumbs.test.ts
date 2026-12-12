import assert from "node:assert/strict";
import { test } from "node:test";
import { tabCrumb } from "./breadcrumbs";

test("the machine hub has no tab crumb; its pages do", () => {
  assert.equal(tabCrumb("machine", "m1", "/machines/m1", "l1"), null);
  assert.equal(tabCrumb("machine", "m1", "/machines/m1/troubleshoot", "l1"), "Ask / fault code");
  assert.equal(tabCrumb("machine", "m1", "/machines/m1/parts", "l1"), "Parts and spares");
  assert.equal(tabCrumb("machine", "m1", "/machines/m1/history", "l1"), "Machine history");
});

test("line pages get their label; unknown pages get none", () => {
  assert.equal(tabCrumb("line", "l1", "/lines/l1", null), null);
  assert.ok(tabCrumb("line", "l1", "/lines/l1/shift", null));
  assert.equal(tabCrumb("line", "l1", "/lines/l1/nope", null), null);
});
