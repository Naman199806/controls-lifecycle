import assert from "node:assert/strict";
import { test } from "node:test";
import { pageHiddenForRole, rolesForPath, sidebarSections } from "../../components/shell/nav-items";
import { APP_ROLES, appRoleForPersona, isAppRole, personaForAppRole, roleForPersona } from "./logic";

const labels = (role: Parameters<typeof sidebarSections>[0] extends infer O ? (O extends { role?: infer R } ? NonNullable<R> : never) : never, admin: boolean) =>
  sidebarSections({ role, admin }).map((s) => [s.label, s.items.map((i) => i.label)] as const);

test("five roles; the extra two ride on the engineer persona and are remembered separately", () => {
  assert.deepEqual(APP_ROLES, ["manager", "maintenance", "line-owner", "quality", "controls"]);
  assert.ok(isAppRole("quality") && isAppRole("controls") && !isAppRole("admin"));
  assert.equal(personaForAppRole("quality"), "engineer");
  assert.equal(appRoleForPersona("engineer", "controls"), "controls");
  assert.equal(appRoleForPersona("engineer", ""), "line-owner");
  assert.equal(appRoleForPersona("manager", "controls"), "manager", "a remembered extra role never overrides a different persona");
  assert.equal(roleForPersona("engineer"), "line-owner", "the original mapping is unchanged");
});

test("Quality sees the plant, tickets (holds and rework), incidents and Improve; not Parts", () => {
  const got = labels("quality", false);
  assert.deepEqual(got.map(([l]) => l), ["My line", "Fix", "Improve"]);
  assert.deepEqual(got[0][1], ["Plants and lines", "Machines"]);
  assert.deepEqual(got[1][1], ["Work orders", "Incidents"]);
});

test("Controls sees the plant, work orders, Review and Alerts (what changed), and Data & setup", () => {
  const got = labels("controls", false);
  assert.deepEqual(got.map(([l]) => l), ["My line", "Data & setup", "Fix", "Improve"]);
  assert.deepEqual(got[3][1], ["Review", "Alerts"]);
  assert.ok(got[1][1].includes("Add data"));
});

test("hidden is not blocked: a page outside the role is flagged, still opens", () => {
  assert.equal(pageHiddenForRole("/spares", "quality", false), true);
  assert.equal(pageHiddenForRole("/work-orders", "quality", false), false);
  assert.equal(pageHiddenForRole("/reports", "controls", false), true);
  assert.equal(pageHiddenForRole("/add-data", "controls", false), false);
  assert.ok(rolesForPath("/review").includes("controls"));
  assert.ok(!rolesForPath("/review").includes("quality") === false);
});
