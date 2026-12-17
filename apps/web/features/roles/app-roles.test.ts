import assert from "node:assert/strict";
import { test } from "node:test";
import { pageHiddenForRole, rolesForPath } from "../../components/shell/nav-items";
import { defaultKeys } from "../sidebar-prefs/logic";
import { pageByKey } from "../sidebar-prefs/pages";
import { APP_ROLES, appRoleForPersona, isAppRole, personaForAppRole, roleForPersona } from "./logic";

const pins = (role: "quality" | "controls") => defaultKeys(role).map((k) => pageByKey(k)!.item.label);

test("five roles, each its own persona (1:1)", () => {
  assert.deepEqual(APP_ROLES, ["manager", "maintenance", "line-owner", "quality", "controls"]);
  assert.ok(isAppRole("quality") && isAppRole("controls") && !isAppRole("admin"));
  assert.equal(personaForAppRole("quality"), "quality");
  assert.equal(personaForAppRole("controls"), "controls");
  assert.equal(appRoleForPersona("controls"), "controls");
  assert.equal(appRoleForPersona("engineer"), "line-owner");
  assert.equal(roleForPersona("engineer"), "line-owner", "the original mapping is unchanged");
});

test("Quality and Controls start with their department's pins", () => {
  // Brief 246: their own pages are the sidebar section now; a person starts with Home and pins the rest.
  assert.deepEqual(pins("quality"), ["Home"]);
  assert.deepEqual(pins("controls"), ["Home"]);
});

test("hidden is not blocked: a page outside the role is flagged, still opens", () => {
  assert.equal(pageHiddenForRole("/spares", "quality", false), true);
  assert.equal(pageHiddenForRole("/work-orders", "quality", false), false);
  assert.equal(pageHiddenForRole("/reports", "controls", false), true);
  assert.equal(pageHiddenForRole("/add-data", "controls", false), false);
  assert.ok(rolesForPath("/review").includes("controls"));
  assert.ok(!rolesForPath("/review").includes("quality") === false);
});
