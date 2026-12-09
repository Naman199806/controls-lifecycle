import { test } from "node:test";
import assert from "node:assert/strict";
import { appRoutes, sample } from "./route-list";
import { activeItem, isActive, NAV_GROUPS, NAV_ITEMS, navGroups, PHONE_BAR, phoneBar, pendingLabel } from "./nav-items";

const item = (label: string) => NAV_ITEMS.find((i) => i.label === label)!;

test("sidebar: 4 groups, at most 11 items, in the brief's order", () => {
  assert.deepEqual(NAV_GROUPS.map((g) => g.label), ["Work", "Parts", "Data", "Admin"]);
  assert.deepEqual(NAV_GROUPS.map((g) => g.items.map((i) => i.label)), [
    ["Home", "Lines", "Incidents", "Review", "Alerts"],
    ["Spares", "Find a part", "Sourcing", "Fixtures and brackets"],
    ["Add data"],
    ["Settings"],
  ]);
  assert.ok(NAV_ITEMS.length <= 11);
  for (const gone of ["Plants", "Installed base", "Upload", "Import assets", "Capture", "Walkdown", "Work orders", "Voice"]) {
    assert.equal(NAV_ITEMS.some((i) => i.label === gone), false, gone);
  }
});

test("Home is active only on the root", () => {
  assert.equal(isActive(item("Home"), "/"), true);
  assert.equal(isActive(item("Home"), "/plants"), false);
});

test("sections match their sub-routes, not look-alikes", () => {
  assert.equal(isActive(item("Lines"), "/plants/plant-akron"), true);
  assert.equal(isActive(item("Lines"), "/machines/mach-filler"), true);
  assert.equal(isActive(item("Lines"), "/linesX"), false);
  assert.equal(isActive(item("Find a part"), "/devices/ENET_1"), true);
  assert.equal(isActive(item("Find a part"), "/installed-base"), true);
  assert.equal(isActive(item("Add data"), "/import/assets"), true);
  assert.equal(isActive(item("Add data"), "/walkdown?machine=m1"), true);
  assert.equal(isActive(item("Settings"), "/settings/api-keys"), true);
  assert.equal(isActive(item("Review"), "/review/"), true);
});

test("active state: every app route maps to exactly one sidebar item (or is deliberately chrome-free)", () => {
  // Pages with no sidebar home: sign-in, invite, onboarding wizard, the design gallery, the OEM portal.
  const NONE = ["/login", "/invite", "/onboarding", "/design", "/oem", "/floor", "/it-review", "/embed", "/try"];
  const routes = appRoutes();
  assert.ok(routes.length > 60, `found ${routes.length} routes`);
  for (const r of routes) {
    const path = sample(r);
    const hits = NAV_ITEMS.filter((i) => isActive(i, path));
    const exempt = NONE.some((n) => path === n || path.startsWith(`${n}/`));
    assert.equal(hits.length, exempt ? 0 : 1, `${r} -> ${hits.map((h) => h.label).join(", ") || "nothing"}`);
  }
});

test("activeItem names the item for breadcrumbs and the phone bar", () => {
  assert.equal(activeItem("/lines/line-a1/pm")?.label, "Lines");
  assert.equal(activeItem("/capture")?.label, "Add data");
  assert.equal(activeItem("/login"), null);
});

test("phone bar: Home, Lines, Incidents, Search, More", () => {
  assert.deepEqual(PHONE_BAR.map((p) => p.label), ["Home", "Lines", "Incidents", "Search", "More"]);
});

test("pending badge label", () => {
  assert.equal(pendingLabel(null), null);
  assert.equal(pendingLabel(0), null);
  assert.equal(pendingLabel(4), "4");
  assert.equal(pendingLabel(50, true), "50+");
});

test("sidebar per persona (brief 104): manager, maintenance, engineer as brief 103; Settings for admins", () => {
  const labels = (g: ReturnType<typeof navGroups>) => g.map((x) => x.items.map((i) => i.label));
  assert.deepEqual(labels(navGroups("manager", { admin: false })), [["Home", "Lines", "Incidents", "Reports"]]);
  assert.deepEqual(labels(navGroups("maintenance", { admin: false })), [["My work", "Incidents"], ["Find a part", "Spares"]]);
  assert.deepEqual(navGroups("engineer", { admin: true }), NAV_GROUPS);
  assert.deepEqual(navGroups(null), NAV_GROUPS, "unknown persona or role: the full sidebar");
  assert.equal(labels(navGroups("engineer", { admin: false })).flat().includes("Settings"), false);
  assert.deepEqual(labels(navGroups("manager", { admin: true })).at(-1), ["Settings"]);
  const manager = navGroups("manager").flatMap((g) => g.items);
  assert.equal(manager.find((i) => i.label === "Reports")!.href, "/reports");
  assert.ok(isActive(manager.find((i) => i.label === "Lines")!, "/machines/m1"));
});

test("phone bar per persona", () => {
  assert.deepEqual(phoneBar("maintenance").map((p) => p.label), ["My work", "Incidents", "Spares", "Search", "More"]);
  assert.deepEqual(phoneBar("manager"), PHONE_BAR);
});
