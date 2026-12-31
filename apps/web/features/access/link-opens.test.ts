import { test } from "node:test";
import assert from "node:assert/strict";
import { SETTINGS_GROUPS } from "../tenants/settings-groups";
import { linkOpens, STAFF_READ, viewerFor, viewOf, type AccessView } from "./logic";

/** A sample person: the matrix for their department and level, plus what the server says it would refuse. */
const person = (department: string, level: string, refused: string[], admin = false): AccessView => ({
  ...viewOf(viewerFor({ department, level, admin }), { userId: "sample", adminName: "Sample admin", visiblePeople: null }), refused,
});
const tabs = (v: AccessView | null) => SETTINGS_GROUPS.flatMap((g) => [...g.items].filter((i) => linkOpens(v, i.href)).map((i) => i.key as string));

const COMPANY = ["/api-keys", "/integrations", "/partners", "/v1/webhooks"];
const owner = person("plant_leadership", "director", [STAFF_READ], true);
const manager = person("plant_leadership", "manager", [STAFF_READ, ...COMPANY, "/ai-usage", "/connections"]);

test("Admin pages are offered to Racklore staff only, and never before that is known", () => {
  for (const href of ["/admin", "/admin/pilots", "/admin/pipeline"]) {
    assert.equal(linkOpens(owner, href), false, "a company owner is not staff");
    assert.equal(linkOpens(manager, href), false);
    assert.equal(linkOpens(null, href), false);
    assert.equal(linkOpens(person("quality", "individual", []), href), true, "staff need not own the company");
  }
});

test("an owner is offered their company's own connection tabs", () => {
  for (const key of ["integrations", "live", "partners", "api_keys", "developers", "ai_usage", "links"]) assert.ok(tabs(owner).includes(key), key);
});

test("a manager is offered no tab that is refused", () => {
  const got = tabs(manager);
  for (const key of ["integrations", "live", "partners", "api_keys", "developers", "ai_usage", "links", "audit"]) assert.equal(got.includes(key), false, key);
  for (const key of ["team", "org", "company"]) assert.ok(got.includes(key), key);
});

test("/company and /departments follow the server's list", () => {
  const refused = person("quality", "individual", ["/company/overview", "/my-team/departments"]);
  assert.equal(linkOpens(refused, "/company"), false);
  assert.equal(linkOpens(refused, "/departments"), false);
  assert.equal(linkOpens(owner, "/company"), true);
});

test("until the viewer is known, ordinary pages are offered", () => {
  assert.equal(tabs(null).length, SETTINGS_GROUPS.reduce((n, g) => n + g.items.length, 0));
  assert.equal(linkOpens(null, "/company"), true);
});
