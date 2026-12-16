/** Brief 231: the five sections per role, hiding by canOpen, department pins, old keys and the fallback addresses. */
import assert from "node:assert/strict";
import { test } from "node:test";
import { PAGE_FALLBACKS } from "../../components/shell/fallbacks";
import { mergedTabs } from "../../components/shell/merged-pages";
import { moduleHref } from "../../components/shell/nav-items";
import { appRoutes } from "../../components/shell/route-list";
import { activeKey, compose, defaultKeys, MAX_PINS, type CanOpen, type Ctx } from "./logic";
import { pageByKey, PAGES } from "./pages";
import { areaKeys, buildSections, departmentFor, type Who } from "./sections";

const who = (over: Partial<Who> = {}): Who => ({ role: "line-owner", department: null, level: null, ...over });
const all: CanOpen = () => true;
const labels = (w: Who, can: CanOpen = all, admin: boolean | null = false) =>
  Object.fromEntries(buildSections(w, { can, admin }).map((s) => [s.key, s.items.map((i) => i.label)]));

test("five fixed sections, in the brief's order", () => {
  const s = buildSections(who(), { can: all, admin: true });
  assert.deepEqual(s.map((x) => x.key), ["me", "area", "work", "know", "setup"]);
  assert.deepEqual(s.map((x) => x.label), ["Me", "My area", "Work", "Know", "Setup"]);
});

test("Me, Work, Know and Setup hold the brief's pages", () => {
  const l = labels(who(), all, true);
  assert.deepEqual(l.me, ["My overview", "My work", "My scorecard", "My contribution", "My goals", "My alerts"]);
  assert.deepEqual(l.work, ["Tickets", "Projects", "PM", "Operator rounds", "Changeovers", "Department queue"]);
  assert.deepEqual(l.know, ["Line book", "Machines", "Parts", "Reports", "KPI library"]);
  assert.deepEqual(l.setup, ["Connect data", "Data health", "Org", "Settings", "Admin"]);
});

test("My area depends on the role, with and without an org position", () => {
  const area = (w: Partial<Who>) => areaKeys(who(w));
  assert.deepEqual(area({}), ["my-lines"]);
  assert.deepEqual(area({ role: "maintenance" }), ["my-machines"]);
  assert.deepEqual(area({ role: "manager" }), ["plant", "team", "department"]);
  assert.deepEqual(area({ role: "quality" }), ["department"]);
  assert.deepEqual(area({ role: "controls" }), ["department"]);
  assert.deepEqual(area({ department: "production", level: "individual" }), ["my-lines"]);
  assert.deepEqual(area({ department: "production", level: "lead" }), ["my-lines", "team", "department"]);
  assert.deepEqual(area({ role: "maintenance", department: "maintenance", level: "manager" }), ["team", "department", "my-machines"]);
  assert.deepEqual(area({ role: "manager", department: "plant_leadership", level: "director" }), ["plant", "team", "department"]);
  assert.deepEqual(area({ department: "npi", level: "individual" }), ["department"]);
});

test("canOpen hides pages; a section with nothing left goes; Setup is for admins and data roles", () => {
  const l = labels(who(), (k) => !["tickets", "me", "my-work", "my-scorecard", "my-contribution", "goals", "my-alerts"].includes(k));
  assert.equal(l.me, undefined);
  assert.equal(l.work.includes("Tickets"), false);
  assert.equal(l.setup, undefined, "not an admin, not a data role");
  assert.deepEqual(labels(who({ role: "controls" }), (k) => k !== "settings" && k !== "admin").setup, ["Connect data", "Data health", "Org"]);
  assert.ok(labels(who(), all, null).setup, "unknown admin (dev mode) is not locked out");
  assert.ok(labels(who({ department: "controls", level: "individual" })).setup);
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

test("role defaults per department, never more than eight, never a page the sections already hold", () => {
  assert.equal(MAX_PINS, 8);
  const inSections = new Set(["me", "my-work", "my-scorecard", "my-contribution", "goals", "my-alerts", "my-lines", "team", "department", "plant", "my-machines",
    "tickets", "projects", "pm", "rounds", "changeovers", "department-queue", "book", "machines", "spares", "reports", "kpi-library",
    "connect-data", "data-health", "org", "settings", "admin"]);
  for (const d of ["plant_leadership", "production", "maintenance", "quality", "controls", "process_engineering", "continuous_improvement", "npi"]) {
    const keys = defaultKeys("line-owner", d);
    assert.equal(keys[0], "home", d);
    assert.ok(keys.length > 1 && keys.length <= MAX_PINS, d);
    for (const k of keys) { assert.ok(pageByKey(k), `${d}: ${k}`); assert.equal(inSections.has(k), false, `${d}: ${k} is already in a section`); }
  }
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
