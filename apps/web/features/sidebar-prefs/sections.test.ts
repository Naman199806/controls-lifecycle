/** Brief 231: the five sections per role, hiding by canOpen, department pins, old keys and the fallback addresses. */
import assert from "node:assert/strict";
import { test } from "node:test";
import { PAGE_FALLBACKS } from "../../components/shell/fallbacks";
import { mergedTabs } from "../../components/shell/merged-pages";
import { moduleHref } from "../../components/shell/nav-items";
import { appRoutes } from "../../components/shell/route-list";
import { activeKey, compose, defaultKeys, MAX_PINS, type CanOpen, type Ctx } from "./logic";
import { pageByKey, PAGES } from "./pages";
import { accessFor, viewerFor } from "../access/logic";
import { areaKeys, buildSections, departmentFor, type Who } from "./sections";

const who = (over: Partial<Who> = {}): Who => ({ role: "line-owner", department: null, level: null, ...over });
const all: CanOpen = () => true;
const labels = (w: Who, can: CanOpen = all, admin: boolean | null = false) =>
  Object.fromEntries(buildSections(w, { can, admin }).map((s) => [s.key, s.items.map((i) => i.label)]));

const DEPTS = ["plant_leadership", "production", "maintenance", "quality", "controls", "process_engineering", "continuous_improvement", "npi"];
// docs/departments.md, "What each department sees in the sidebar" (brief 246): the agreed list.
const AGREED: Record<string, string[]> = {
  plant_leadership: ["Plant", "Departments", "Goals", "Weekly review", "Projects", "Tickets", "Reports", "People"],
  production: ["My lines", "Tickets", "Floor view", "Operator rounds", "Changeovers", "Weekly review", "Line book", "Projects"],
  maintenance: ["My machines", "Work orders", "PM", "Spares", "Fault history", "Machines", "Floor view", "Incidents"],
  quality: ["My lines", "Tickets", "Incidents", "Operator rounds", "Line book", "Weekly review", "Reports"],
  controls: ["Machines", "What changed", "HMI screens", "Connect data", "Data health", "Tickets", "Line book"],
  process_engineering: ["Line book", "Engineering changes", "Changeovers", "Machines", "Projects", "KPI library", "Tickets"],
  continuous_improvement: ["Projects", "Ideas", "Weekly review", "Results", "Reports", "Tickets"],
  npi: ["Launches", "Launch issues and PPAP", "Projects", "Line book", "Machines", "Tickets", "Reports"],
};
const canFor = (department: string, level: string): CanOpen => {
  const v = viewerFor({ department, level });
  return (key) => key === "department" || accessFor(key, v) !== "none";   // the own department page is always open (canOpenIn)
};

test("Me, then the department's own section, then Setup for admins", () => {
  const s = buildSections(who(), { can: all, admin: true });
  assert.deepEqual(s.map((x) => x.key), ["me", "area", "setup"]);
  assert.deepEqual(s.map((x) => x.label), ["Me", "Production", "Setup"]);
  const l = labels(who(), all, true);
  assert.deepEqual(l.me, ["My overview", "My work", "My scorecard", "My contribution", "My goals", "My alerts"]);
  assert.deepEqual(l.setup, ["Org", "Settings", "Admin"]);
  assert.equal(labels(who(), all, false).setup, undefined, "only admins get Setup");
  assert.equal(labels(who({ role: "controls" }), all, false).setup, undefined, "not even controls");
  assert.ok(labels(who(), all, null).setup, "unknown admin (dev mode) is not locked out");
});

for (const d of DEPTS) {
  test(`${d}: the sidebar is exactly its row in docs/departments.md, 6-9 items, plus Me`, () => {
    const s = buildSections(who({ department: d, level: "individual" }), { can: canFor(d, "individual"), admin: false });
    assert.deepEqual(s.map((x) => x.key), ["me", "area"]);
    const area = s.find((x) => x.key === "area")!.items.map((i) => i.label);
    assert.deepEqual(area, AGREED[d]);
    assert.ok(area.length >= 6 && area.length <= 9, `${d}: ${area.length}`);
  });
  test(`${d}: leads and managers add My team and My department; every entry opens a page`, () => {
    const s = buildSections(who({ department: d, level: "manager" }), { can: canFor(d, "manager"), admin: false });
    const area = s.find((x) => x.key === "area")!.items;
    assert.deepEqual(area.map((i) => i.label), [...AGREED[d], "My team", "My department"]);
    for (const i of area) assert.ok(pageByKey(i.key!), `${d}: ${i.key}`);
  });
}

test("Quality sees no HMI screens, PLC changes or Spares, and may not open them", () => {
  const items = labels(who({ department: "quality", level: "individual" }), canFor("quality", "individual"));
  for (const hidden of ["HMI screens", "What changed", "Spares", "Sourcing", "Connect data"]) {
    assert.equal(Object.values(items).flat().includes(hidden), false, hidden);
  }
  const v = viewerFor({ department: "quality", level: "individual" });
  for (const key of ["hmi", "what-changed", "spares"]) assert.equal(accessFor(key, v), "none", key);
});

test("My area depends on the role, with and without an org position", () => {
  const area = (w: Partial<Who>) => areaKeys(who(w));
  assert.deepEqual(area({}).slice(0, 2), ["my-lines", "tickets"]);
  assert.deepEqual(area({ role: "maintenance" }).slice(0, 2), ["my-machines", "work-orders"]);
  assert.deepEqual(area({ role: "manager" }).slice(0, 2), ["plant", "departments"]);
  assert.deepEqual(area({ role: "quality" }).slice(-1), ["reports"]);
  assert.deepEqual(area({ role: "controls" }).slice(0, 2), ["machines", "what-changed"]);
  assert.deepEqual(area({ department: "production", level: "lead" }).slice(-2), ["team", "department"]);
  assert.deepEqual(area({ role: "manager", department: "plant_leadership", level: "director" }).slice(-2), ["team", "department"]);
  assert.equal(area({ department: "npi", level: "individual" })[0], "launches");
  assert.equal(area({ role: "manager" }).includes("team"), true, "the old manager role leads");
});

test("canOpen hides pages; a section with nothing left goes", () => {
  const l = labels(who(), (k) => !["tickets", "me", "my-work", "my-scorecard", "my-contribution", "goals", "my-alerts"].includes(k));
  assert.equal(l.me, undefined);
  assert.equal(l.area.includes("Tickets"), false);
  assert.ok(l.area.includes("Projects"));
  assert.equal(l.setup, undefined, "not an admin");
});

test("a page the department row holds is not listed twice (Goals for leadership)", () => {
  const l = labels(who({ department: "plant_leadership", level: "individual" }));
  assert.ok(l.area.includes("Goals"));
  assert.equal(l.me.includes("My goals"), false);
});

test("dynamic pages point at me and my department once known", () => {
  const me = { userId: "u 1", departmentId: "d1", departmentKey: "quality" };
  const href = (key: string, m = {}) => moduleHref(pageByKey(key)!.item, "line-a1", m);
  assert.equal(href("my-contribution", me), "/people/u%201");
  assert.equal(href("my-contribution"), "/me");
  assert.equal(href("department", me), "/departments/d1");
  assert.equal(href("department-queue", me), "/departments/quality/work");
  assert.equal(href("department-queue"), "/departments");
  assert.equal(href("changeovers"), "/lines/line-a1/changeovers");
  assert.equal(href("weekly-review"), "/lines/line-a1/review");
  assert.equal(moduleHref(pageByKey("weekly-review")!.item, null), "/review");
  const sections = buildSections(who(), { can: all, admin: false, me });
  const mine = sections.find((s) => s.key === "me")!.items;
  assert.equal(activeKey("/people/u%201", [pageByKey("team")!.item, ...mine]), "my-contribution");
});

test("a person starts with Home only: the department's pages are the sidebar, pins add up to eight more", () => {
  assert.equal(MAX_PINS, 8);
  for (const d of DEPTS) assert.deepEqual(defaultKeys("line-owner", d), ["home"], d);
  assert.equal(departmentFor("line-owner", null), "production");
  assert.equal(departmentFor("manager", null), "plant_leadership");
  assert.equal(departmentFor("manager", "npi"), "npi");
  assert.deepEqual(defaultKeys("quality"), defaultKeys(null, "quality"));
});

test("a plant default still wins over the department default", () => {
  const ctx: Ctx = { role: "quality", admin: true, roleDefault: ["tickets"], locked: [], department: "quality" };
  assert.deepEqual(compose(null, ctx).pins.map((p) => p.key), ["home", "tickets"]);
});

test("old saved keys move to the merged pages, once", () => {
  const ctx: Ctx = { role: "line-owner", admin: false, roleDefault: null, locked: ["add-data"] };
  const saved = { pins: ["home", "my-line", "lines", "plant-overview", "review", "weekly-review"].map((key) => ({ key })), groups: [] };
  assert.deepEqual(compose(saved, ctx).pins.map((p) => p.key), ["home", "my-lines", "plant", "weekly-review", "connect-data"]);
});

test("canOpen from 230 hides pins with the note's count", () => {
  const ctx: Ctx = { role: "maintenance", admin: true, roleDefault: null, locked: [], can: (k) => k !== "capture" };
  const view = compose({ pins: [{ key: "home" }, { key: "capture" }], groups: [] }, ctx);
  assert.deepEqual([view.pins.map((p) => p.key), view.hidden], [["home"], 1]);
});

test("merged pages are tabs of one page", () => {
  const t = (p: string, line: string | null = "l1") => mergedTabs(p, line)?.tabs.map((x) => [x.label, x.href, x.current]);
  assert.deepEqual(t("/review"), [["Weekly review", "/lines/l1/review", false], ["Review", "/review", true]]);
  assert.deepEqual(t("/lines/l2/review"), [["Weekly review", "/lines/l2/review", true], ["Review", "/review", false]]);
  assert.deepEqual(t("/upload"), [["Connect data", "/add-data", false], ["Uploads", "/upload", true]]);
  assert.deepEqual(t("/add-data/"), [["Connect data", "/add-data", true], ["Uploads", "/upload", false]]);
  assert.equal(t("/review", null)![0][1], "/lines");
  assert.equal(mergedTabs("/tickets", "l1"), null);
});

test("addresses whose page another brief builds fall back to a page that exists, and stop once it does", () => {
  const routes = new Set(appRoutes());
  assert.deepEqual(PAGE_FALLBACKS.map((f) => f.source), ["/me", "/my-lines", "/plant", "/plant/:id"]);
  for (const f of PAGE_FALLBACKS) assert.ok(routes.has(f.destination.replace(":id", "[id]")), f.destination);
  for (const p of PAGES) assert.ok(routes.has(p.item.href) || PAGE_FALLBACKS.some((f) => f.source === p.item.href), `${p.key}: ${p.item.href}`);
});
