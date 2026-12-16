import assert from "node:assert/strict";
import { test } from "node:test";
import { pageHiddenForRole, rolesForPath } from "../../components/shell/nav-items";
import { defaultKeys } from "../sidebar-prefs/logic";
import { pageByKey } from "../sidebar-prefs/pages";
import { APP_ROLES, appRoleForPersona, isAppRole, personaForAppRole, roleForPersona } from "./logic";

const pins = (role: "quality" | "controls") => defaultKeys(role, false).map((k) => pageByKey(k)!.item.label);

test("five roles, each its own persona (1:1)", () => {
  assert.deepEqual(APP_ROLES, ["manager", "maintenance", "line-owner", "quality", "controls"]);
  assert.ok(isAppRole("quality") && isAppRole("controls") && !isAppRole("admin"));
  assert.equal(personaForAppRole("quality"), "quality");
  assert.equal(personaForAppRole("controls"), "controls");
  assert.equal(appRoleForPersona("controls"), "controls");
  assert.equal(appRoleForPersona("engineer"), "line-owner");
  assert.equal(roleForPersona("engineer"), "line-owner", "the original mapping is unchanged");
});

test("Quality starts with tickets, rounds, the line book and reports", () => {
  assert.deepEqual(pins("quality"), ["Home", "Tickets", "Operator rounds", "Line book", "Reports"]);
});

test("Controls starts with tickets and the data: connect, health, what changed", () => {
  assert.deepEqual(pins("controls"), ["Home", "Tickets", "Connect data", "Data health", "What changed"]);
});

test("hidden is not blocked: a page outside the role is flagged, still opens", () => {
  assert.equal(pageHiddenForRole("/spares", "quality", false), true);
  assert.equal(pageHiddenForRole("/work-orders", "quality", false), false);
  assert.equal(pageHiddenForRole("/reports", "controls", false), true);
  assert.equal(pageHiddenForRole("/add-data", "controls", false), false);
  assert.ok(rolesForPath("/review").includes("controls"));
  assert.ok(!rolesForPath("/review").includes("quality") === false);
});
