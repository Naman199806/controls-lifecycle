import assert from "node:assert/strict";
import { test } from "node:test";
import { NAV_SECTIONS, pageHiddenForRole, rolesForPath, sidebarSections } from "../../components/shell/nav-items";
import { isRole, migratedPersona, parseRole, personaForRole, ROLES, roleForPersona } from "./logic";

test("only the five roles parse; anything else is ignored", () => {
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

test("persona and role are 1:1", () => {
  for (const r of ROLES) assert.equal(roleForPersona(personaForRole(r)), r);
  assert.equal(personaForRole("line-owner"), "engineer");
});

test("the old stored role preference migrates to a persona; junk is ignored", () => {
  assert.equal(migratedPersona("manager"), "manager");
  assert.equal(migratedPersona("line-owner"), "engineer");
  assert.equal(migratedPersona("maintenance"), "maintenance");
  assert.equal(migratedPersona("admin"), null);
  assert.equal(migratedPersona(null), null);
});

test("the sidebar order follows the role; no role keeps the default order", () => {
  const keys = (r: Parameters<typeof sidebarSections>[0] extends infer O ? (O extends { role?: infer R } ? R : never) : never) => sidebarSections({ role: r, admin: true }).map((s) => s.key);
  assert.deepEqual(keys(null), NAV_SECTIONS.map((s) => s.key));
  assert.equal(keys("maintenance")[0], "maintenance");
  assert.equal(keys("manager")[0], "improve");
  assert.equal(keys("line-owner")[0], "plant");
});

const labels = (role: import("./logic").Role, admin: boolean) =>
  sidebarSections({ role, admin }).map((s) => [s.label, s.items.map((i) => i.label)] as const);

test("plant manager sees My line (lines), Improve and nothing of Fix, Parts or More", () => {
  assert.deepEqual(labels("manager", false), [["Improve", ["Review", "Alerts", "Reports", "Goals"]], ["My line", ["Plants and lines", "Line book"]]]);
});

test("maintenance sees Fix, Parts and its machines; not Improve or Data & setup", () => {
  const got = labels("maintenance", false);
  assert.deepEqual(got.map(([l]) => l), ["Fix", "Parts", "My line"]);
  assert.deepEqual(got[2][1], ["Plants and lines", "Machines", "Floor view", "Walkdown", "Line book"]);
});

test("line owner sees My line, work orders and incidents, Improve; not Parts or Data & setup", () => {
  const got = labels("line-owner", false);
  assert.deepEqual(got.map(([l]) => l), ["My line", "Fix", "Improve"]);
  assert.deepEqual(got[1][1], ["Work orders", "Incidents"]);
});

test("owners and admins also see Data & setup, whatever the role", () => {
  for (const r of ROLES.filter((x) => x !== "controls")) {   // Controls has Data & setup of its own (app-roles.test.ts)
    const got = labels(r, true);
    assert.deepEqual(got.at(-1), ["Data & setup", ["Add data", "Settings", "Admin"]], r);
    assert.equal(labels(r, false).some(([l]) => l === "Data & setup"), false, r);
  }
});

test("a page outside the role is flagged (it still opens); Home and unlisted pages never are", () => {
  assert.equal(pageHiddenForRole("/work-orders", "manager", false), true);
  assert.equal(pageHiddenForRole("/work-orders", "manager", true), true);
  assert.equal(pageHiddenForRole("/settings/team", "manager", true), false);
  assert.equal(pageHiddenForRole("/settings/team", "manager", false), true);
  assert.equal(pageHiddenForRole("/", "manager", false), false);
  assert.equal(pageHiddenForRole("/login", "manager", false), false);
  assert.equal(pageHiddenForRole("/work-orders", null, false), false);
  assert.deepEqual(rolesForPath("/work-orders"), ["line-owner", "maintenance", "quality", "controls"]);
});
