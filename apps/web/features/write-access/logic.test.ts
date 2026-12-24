import { test } from "node:test";
import assert from "node:assert/strict";
import { gateForPath, mayDo, whoCan } from "./logic";

const cell = (allowed: boolean) => ({ allowed, default: allowed, tightened: false, locked: false });
const view = {
  roles: [{ id: "manager", label: "Plant manager" }, { id: "quality", label: "Quality" }],
  matrix: [{ action: "plant_settings.lines", domain: "plant_settings", label: "Set up lines", roles: { manager: cell(true), quality: cell(false) } }],
  me: { role: "quality", tenant_admin: false, allowed: ["tickets.create"] },
};

test("names the roles that can", () => {
  assert.equal(whoCan(view, "plant_settings.lines"), "Owners, admins and these roles can change this: Plant manager.");
  assert.equal(whoCan(view, "company.settings"), "Only owners and admins can change this.");
});

test("refuses only what the server says, and nothing while unknown", () => {
  assert.equal(mayDo(view, "plant_settings.lines"), false);
  assert.equal(mayDo(view, "tickets.create"), true);
  assert.equal(mayDo(null, "company.settings"), true);
});

test("holds setup pages and never a floor page", () => {
  assert.equal(gateForPath("/settings/security"), "company.settings");
  assert.equal(gateForPath("/lines/abc/setup"), "plant_settings.lines");
  for (const floor of ["/floor", "/capture", "/tickets", "/lines/abc/handover", "/machines/abc/pm", "/lines/abc/projects"])
    assert.equal(gateForPath(floor), null, floor);
});
