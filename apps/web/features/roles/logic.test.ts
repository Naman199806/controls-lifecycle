import assert from "node:assert/strict";
import { test } from "node:test";
import { NAV_SECTIONS, sidebarSections } from "../../components/shell/nav-items";
import { isRole, parseRole, ROLES, roleForPersona } from "./logic";

test("only the three roles parse; anything else is ignored", () => {
  assert.equal(parseRole("manager"), "manager");
  assert.equal(parseRole("line-owner"), "line-owner");
  assert.equal(parseRole("admin"), null);
  assert.equal(parseRole(null), null);
  assert.deepEqual(ROLES.filter(isRole), ROLES);
});

test("a persona maps to its role", () => {
  assert.equal(roleForPersona("engineer"), "line-owner");
  assert.equal(roleForPersona("manager"), "manager");
  assert.equal(roleForPersona(null), null);
});

test("the sidebar order follows the role and no item disappears", () => {
  const keys = (r: Parameters<typeof sidebarSections>[0] extends infer O ? (O extends { role?: infer R } ? R : never) : never) => sidebarSections({ role: r }).map((s) => s.key);
  assert.deepEqual(keys(null), NAV_SECTIONS.map((s) => s.key));
  assert.equal(keys("maintenance")[0], "maintenance");
  assert.equal(keys("manager")[0], "improve");
  assert.equal(keys("line-owner")[0], "plant");
  for (const r of ROLES) {
    const items = sidebarSections({ role: r }).flatMap((s) => s.items.map((i) => i.href)).sort();
    assert.deepEqual(items, NAV_SECTIONS.flatMap((s) => s.items.map((i) => i.href)).sort());
  }
});
