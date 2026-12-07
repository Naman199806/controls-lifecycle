import { test } from "node:test";
import assert from "node:assert/strict";
import { isActive, NAV_ITEMS, pendingLabel } from "./nav-items";

const item = (label: string) => NAV_ITEMS.find((i) => i.label === label)!;

test("Home is active only on the root", () => {
  assert.equal(isActive(item("Home"), "/"), true);
  assert.equal(isActive(item("Home"), "/plants"), false);
});

test("sections match their sub-routes, not look-alikes", () => {
  assert.equal(isActive(item("Plants"), "/plants/plant-akron"), true);
  assert.equal(isActive(item("Plants"), "/machines/mach-filler"), true);
  assert.equal(isActive(item("Plants"), "/plantsX"), false);
  assert.equal(isActive(item("Installed base"), "/devices/ENET_1"), true);
  assert.equal(isActive(item("Settings"), "/settings/api-keys"), true);
  assert.equal(isActive(item("Review"), "/review/"), true);
});

test("exactly one item is active per route", () => {
  for (const path of ["/", "/plants", "/lines/l1", "/installed-base", "/review", "/capture", "/upload", "/settings/team"]) {
    assert.equal(NAV_ITEMS.filter((i) => isActive(i, path)).length, 1, path);
  }
});

test("pending badge label", () => {
  assert.equal(pendingLabel(null), null);
  assert.equal(pendingLabel(0), null);
  assert.equal(pendingLabel(4), "4");
  assert.equal(pendingLabel(50, true), "50+");
});
