import { test } from "node:test";
import assert from "node:assert/strict";
import { accessFor, accessForPath, canOpenIn, isWriteLabel, openToAll, pageForPath, viewerFor, viewOf, mayRead } from "./logic";

const view = (persona: string, extra: Partial<Parameters<typeof viewOf>[1]> = {}) =>
  viewOf(viewerFor({ persona }), { userId: "me", adminName: "Dana", visiblePeople: ["me"], ...extra });

test("the old roles are aliases of department and level", () => {
  assert.deepEqual(viewerFor({ persona: "engineer" }), { department: "production", level: "lead", admin: false, hasReports: true });
  assert.equal(viewerFor({ persona: "manager" }).department, "plant_leadership");
  assert.equal(viewerFor({ department: "npi", persona: "manager" }).department, "npi");
});

test("the matrix decides, admins open everything, unknown keys are closed", () => {
  const tech = viewerFor({ persona: "maintenance" });
  assert.equal(accessFor("tickets", tech), "open");
  assert.equal(accessFor("settings", tech), "none");
  assert.equal(accessFor("connect-data", tech), "none");   // brief 246: controls only
  assert.equal(accessFor("hmi", tech), "none");
  assert.equal(accessFor("book", tech), "read-only");
  assert.equal(accessFor("team", tech), "none");
  assert.equal(accessFor("nonsense", tech), "none");
  assert.equal(accessFor("admin", { ...tech, admin: true }), "open");
});

test("paths map to the most specific page; sign-in and tokened links have none", () => {
  assert.equal(pageForPath("/settings/permissions?x=1"), "permissions");
  assert.equal(pageForPath("/settings/team/"), "settings");
  assert.equal(pageForPath("/lines/l1/data"), "connect-data");
  assert.equal(pageForPath("/floor/t/abc"), null);
  assert.equal(pageForPath("/login"), null);
});

test("another department's pages are blocked, your own open", () => {
  const q = view("quality");
  assert.equal(accessForPath("/departments/dept-quality", q)?.access, "open");
  assert.equal(accessForPath("/departments/npi/work", q)?.access, "none");
  assert.equal(accessForPath("/departments/abc/work", { ...q, departmentIds: { abc: "quality" } })?.access, "open");
  assert.equal(accessForPath("/departments/npi", view("manager"))?.access, "open");
});

test("a person's pages open only when you can see them", () => {
  const lead = view("engineer", { visiblePeople: ["me", "u2"] });
  assert.equal(accessForPath("/people/u2", lead)?.access, "open");
  assert.equal(accessForPath("/people/u9/one-pager", lead)?.access, "none");
  assert.equal(accessForPath("/team/u9", lead)?.access, "none");
  assert.equal(accessForPath("/team/projects", lead)?.access, "open");
  assert.equal(accessForPath("/people/u9", { ...lead, visiblePeople: null })?.access, "open");
});

test("menus: hidden only once it is known you cannot open it", () => {
  assert.equal(canOpenIn(null, "admin"), true);
  assert.equal(canOpenIn(view("maintenance"), "admin"), false);
  assert.equal(canOpenIn(view("maintenance"), "tickets"), true);
  assert.equal(canOpenIn(view("maintenance"), "department"), true);
});

test("only pages restricted for someone wait for the viewer", () => {
  assert.equal(openToAll("tickets"), true);
  assert.equal(openToAll("settings"), false);
  assert.equal(openToAll("people"), false);
});

test("write controls are told apart from navigation and filters", () => {
  for (const s of ["Save permissions", "+ New ticket", "Delete", "Import CSV", "Close ticket"]) assert.equal(isWriteLabel(s), true, s);
  for (const s of ["Search", "Close", "Overview", "Next week", "Export CSV", "", null]) assert.equal(isWriteLabel(s), false, String(s));
});

test("a part asks unless the server's list says it would be refused (brief 386)", () => {
  const v = { ...view("quality"), refused: ["/partners", "/plants/p1/overview"] };
  assert.equal(mayRead(v, "/partners"), false);
  assert.equal(mayRead(v, "/plants/p1/overview"), false);
  assert.equal(mayRead(v, "/plants/p2/overview"), true);
  assert.equal(mayRead(view("quality"), "/partners"), true);   // no list, as in the demo: the server decides
  assert.equal(mayRead(null, "/partners"), true);
});
