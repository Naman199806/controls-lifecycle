import assert from "node:assert/strict";
import { test } from "node:test";
import { pageHiddenForRole, rolesForPath } from "../../components/shell/nav-items";
import { defaultKeys } from "../sidebar-prefs/logic";
import { pageByKey } from "../sidebar-prefs/pages";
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

const pins = (role: import("./logic").Role, admin: boolean) => defaultKeys(role, admin).map((k) => pageByKey(k)!.item.label);

test("brief 221: each role starts with its own pins", () => {
  assert.deepEqual(pins("manager", false), ["Home", "Plant overview", "Weekly review", "Projects", "Tickets"]);
  assert.deepEqual(pins("maintenance", false), ["Home", "My work", "Tickets", "PM", "Machines", "Floor view"]);
  assert.deepEqual(pins("line-owner", false), ["Home", "My line", "Tickets", "Projects", "Line book", "Weekly review"]);
});

test("owners and admins also start with Settings, whatever the role", () => {
  for (const r of ROLES) {
    assert.equal(pins(r, true).at(-1), "Settings", r);
    assert.equal(pins(r, false).includes("Settings"), false, r);
  }
});

test("a page outside the role is flagged (it still opens); Home and unlisted pages never are", () => {
  assert.equal(pageHiddenForRole("/spares", "manager", false), true);
  assert.equal(pageHiddenForRole("/spares", "manager", true), true);
  assert.equal(pageHiddenForRole("/work-orders", "manager", false), false, "brief 221: managers pin Tickets");
  assert.equal(pageHiddenForRole("/settings/team", "manager", true), false);
  assert.equal(pageHiddenForRole("/settings/team", "manager", false), true);
  assert.equal(pageHiddenForRole("/", "manager", false), false);
  assert.equal(pageHiddenForRole("/login", "manager", false), false);
  assert.equal(pageHiddenForRole("/work-orders", null, false), false);
  assert.deepEqual(rolesForPath("/work-orders"), ["line-owner", "manager", "maintenance", "quality", "controls"]);
});
