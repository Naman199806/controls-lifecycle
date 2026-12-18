import { test } from "node:test";
import assert from "node:assert/strict";
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { PAGE_FALLBACKS } from "./fallbacks";
import { appRoutes, sample } from "./route-list";
import {
  activeItem, focusKeep, matchModules, isActive, NAV_GROUPS, NAV_ITEMS, NAV_SECTIONS, navGroups, PHONE_BAR, phoneBar, pendingLabel,
  moduleHref, PUBLIC_FOLDERS, SECTION_ITEMS, sectionItem, sectionOf,
} from "./nav-items";

const mod = (label: string) => SECTION_ITEMS.find((i) => i.label === label)!;

/* ---------- Brief 162 / 221: the module map behind the pins and More tools ---------- */

test("brief 221: every module has a unique key and label; admin modules are marked", () => {
  const keys = SECTION_ITEMS.map((i) => i.key);
  assert.ok(keys.every(Boolean));
  assert.equal(new Set(keys).size, keys.length, "keys are stored with pins: never repeat one");
  const labels = SECTION_ITEMS.map((i) => i.label);
  assert.equal(new Set(labels).size, labels.length);
  assert.deepEqual(SECTION_ITEMS.filter((i) => i.admin).map((i) => i.label), ["Settings", "Admin"]);
});

test("brief 178: every module stays searchable, and Tickets is found by its old name", () => {
  for (const q of ["roi", "hmi", "voice", "use cases", "fixtures", "move from"]) assert.ok(matchModules(q).length > 0, q);
  assert.equal(matchModules("roi")[0].href, "/roi");
  assert.equal(matchModules("work orders")[0].label, "Tickets");
});

test("brief 178: old URLs still work: duplicates redirect, moved modules keep their address", () => {
  const app = fileURLToPath(new URL("../../app", import.meta.url));
  const src = (p: string) => readFileSync(join(app, p, "page.tsx"), "utf8");
  // the daily meeting is the Handover page's daily view (brief 180); the old URL redirects to it
  assert.match(src("lines/[id]/meeting"), /legacyRedirect/);
  assert.match(src("lines/[id]/meeting"), /router\.replace/);
  for (const href of ["/roi", "/use-cases", "/hmi", "/voice", "/cad", "/migrate"]) assert.ok(appRoutes().includes(href), href);
  assert.equal(sectionItem("/lines/x/meeting")?.label, "Plant");
});

test("brief 231: Home, then the module map's groups and names (merged pages appear once)", () => {
  assert.equal(SECTION_ITEMS[0].label, "Home");
  assert.deepEqual(NAV_SECTIONS.map((s) => s.label), ["Lines and plant", "Fix", "Improve", "Parts", "Data & setup", "Other"]);
  assert.deepEqual(NAV_SECTIONS.map((s) => s.items.map((i) => i.label)), [
    ["My lines", "Plant", "Company", "Projects", "My team", "My department", "Departments", "People", "Machines", "My machines", "Floor view", "Operator rounds", "Changeovers", "Walkdown", "Line book", "Fault history", "Launches", "Ideas"],
    ["Tickets", "Work orders", "Launch issues and PPAP", "Engineering changes", "Incidents", "My work", "PM", "Department queue", "Capture a fix"],
    ["My overview", "My scorecard", "My contribution", "My goals", "My alerts", "Weekly review", "Alerts", "Reports", "Results", "KPI library"],
    ["Find a part", "Parts", "Installed base", "Sourcing"],
    ["Connect data", "Data health", "What changed", "Org", "Settings", "Admin"],
    ["HMI screens", "Voice notes", "Use cases", "ROI", "Fixtures and brackets", "Move from another system"],
  ]);
  assert.equal(mod("Weekly review").badge, "review");
  assert.equal(mod("My alerts").badge, "alerts");
});

test("each module lights up on its own pages and the `also` ones, not look-alikes", () => {
  for (const [path, label] of [
    ["/plants/plant-akron", "Plant"], ["/lines/line-a1/pm", "Plant"], ["/lines", "Plant"], ["/machines/mach-press/history", "Machines"],
    ["/work-orders/stops", "Work orders"], ["/tickets/t-1", "Tickets"], ["/projects", "Projects"], ["/company", "Company"], ["/floor/rounds", "Operator rounds"],
    ["/devices/ENET_1", "Installed base"], ["/import/assets", "Connect data"], ["/upload", "Connect data"], ["/settings/plan", "Settings"],
    ["/settings/kpis", "KPI library"], ["/settings/org", "Org"], ["/admin/go-live", "Admin"], ["/it-review/tok-1", "Settings"], ["/me/alerts", "My alerts"],
    ["/me/scorecard", "My scorecard"], ["/departments/quality/work", "My department"], ["/walkdown?machine=m1", "Walkdown"], ["/review/", "Weekly review"], ["/", "Home"],
  ]) assert.equal(sectionItem(path)?.label, label, path);
  assert.equal(sectionItem("/linesX"), null);
  assert.equal(sectionItem("/login"), null);
  assert.equal(sectionOf("/work-orders/stops"), "maintenance");
  assert.equal(sectionOf("/voice"), "other");
  assert.equal(sectionOf("/roi"), "other");
  assert.equal(sectionOf("/"), null);
});

test("route coverage: every top-level app folder is in a section, reachable from one, or public", () => {
  const app = fileURLToPath(new URL("../../app", import.meta.url));
  const folders = readdirSync(app).filter((n) => statSync(join(app, n)).isDirectory() && !/^[(_]/.test(n));
  assert.ok(folders.length > 30, `found ${folders.length} folders`);
  const missing = folders.filter((f) => !PUBLIC_FOLDERS.includes(f) && !SECTION_ITEMS.some((i) => isActive(i, `/${f}`)));
  assert.deepEqual(missing, [], `put these in a section (nav-items.ts NAV_SECTIONS) or PUBLIC_FOLDERS: ${missing.join(", ")}`);
});

test("route coverage: every page maps to exactly one module (public pages to at most one)", () => {
  const routes = appRoutes();
  assert.ok(routes.length > 60, `found ${routes.length} routes`);
  for (const r of routes) {
    const path = sample(r);
    // nested addresses (/floor/rounds under /floor) count as one: the longest match wins
    const found = sectionItem(path);
    const hits = found ? [found] : [];
    const pub = PUBLIC_FOLDERS.includes(path.split("/")[1]);
    assert.ok(pub ? hits.length <= 1 : hits.length === 1, `${r} -> ${hits.map((h) => h.label).join(", ") || "nothing"}`);
  }
});

test("every module link opens a real page", () => {
  const pages = new Set(appRoutes());
  for (const i of SECTION_ITEMS) {
    // pages other briefs build have a stand-in until they land (./fallbacks.ts)
    assert.ok(pages.has(i.href) || PAGE_FALLBACKS.some((f) => f.source === i.href), `${i.label}: ${i.href} has no page.tsx`);
    if (i.lineHref) assert.ok(pages.has(`/lines/[id]${i.lineHref}`), `${i.label}: /lines/[id]${i.lineHref} has no page.tsx`);
  }
  // /machines and /hmi have list pages (brief 167): they open them, whatever line is known
  assert.equal(moduleHref(mod("Machines"), "line a1"), "/machines");
  assert.equal(moduleHref(mod("HMI screens"), null), "/hmi");
  assert.equal(moduleHref(mod("Tickets"), "line-a1"), "/tickets");
  assert.equal(moduleHref(mod("My lines"), "line-a1"), "/my-lines");
  assert.equal(moduleHref(mod("PM"), "line-a1"), "/lines/line-a1/pm");
  assert.equal(moduleHref(mod("PM"), null), "/lines");
});

test("pilot focus trims modules: the five are not repeated, the rest stays only if focus keeps it under More", () => {
  const five = [
    { href: "/", label: "Home", icon: "home" as const },
    { href: "/incidents", label: "Stops", icon: "incidents" as const, also: ["/my-work"] },
    { href: "/lines/line-a1/hub", label: "Line main", icon: "lines" as const },
    { href: "/settings/plan", label: "Results", icon: "reports" as const },
    { href: "/review", label: "Review", icon: "review" as const, also: ["/workspace"] },
  ];
  // what focus keeps under More for a maintenance tech: My work, Find a part, Spares
  const more = navGroups("maintenance", { admin: false }).flatMap((g) => g.items).filter((i) => !five.some((f) => f.href === i.href));
  const keep = focusKeep(five, more);
  const kept = SECTION_ITEMS.filter((i) => i.key !== "home" && keep(i)).map((i) => i.label);
  // My work is under Stops (one of the five); Find a part keeps Installed base, as it did under More
  for (const l of ["Line book", "Find a part", "Parts", "Installed base"]) assert.ok(kept.includes(l), l);
  for (const l of ["My work", "Incidents", "Weekly review", "Tickets"]) assert.equal(kept.includes(l), false, l);
});

/* ---------- Brief 103/104 groups: kept for focus, search, breadcrumbs ---------- */

const item = (label: string) => NAV_ITEMS.find((i) => i.label === label)!;

test("legacy groups are unchanged (pilot focus, search and breadcrumbs read them)", () => {
  assert.deepEqual(NAV_GROUPS.map((g) => g.items.map((i) => i.label)), [
    ["Home", "Lines", "Incidents", "Review", "Alerts", "Line book"],
    ["Spares", "Find a part", "Sourcing", "Fixtures and brackets"],
    ["Connect data"],
    ["Settings"],
  ]);
  assert.equal(isActive(item("Home"), "/"), true);
  assert.equal(isActive(item("Lines"), "/machines/mach-filler"), true);
  assert.equal(activeItem("/capture")?.label, "Connect data");
  assert.equal(activeItem("/login"), null);
});

test("phone bar: Home, Lines, Incidents, Search, More; maintenance gets My work first", () => {
  assert.deepEqual(PHONE_BAR.map((p) => p.label), ["Home", "Lines", "Incidents", "Search", "More"]);
  assert.deepEqual(phoneBar("maintenance").map((p) => p.label), ["My work", "Incidents", "Spares", "Search", "More"]);
  assert.deepEqual(phoneBar("manager"), PHONE_BAR);
});

test("pending badge label", () => {
  assert.equal(pendingLabel(null), null);
  assert.equal(pendingLabel(0), null);
  assert.equal(pendingLabel(4), "4");
  assert.equal(pendingLabel(50, true), "50+");
});

test("legacy sidebar per persona (focus More is built from it)", () => {
  const labels = (g: ReturnType<typeof navGroups>) => g.map((x) => x.items.map((i) => i.label));
  assert.deepEqual(labels(navGroups("manager", { admin: false })), [["Home", "Lines", "Incidents", "Reports", "Line book"]]);
  assert.deepEqual(labels(navGroups("maintenance", { admin: false })), [["My work", "Incidents", "Line book"], ["Find a part", "Spares"]]);
  assert.deepEqual(navGroups(null), NAV_GROUPS);
});

/* ---------- Brief 266: a sidebar entry opens the page its name says ---------- */

test("brief 266: Fault history opens the machines (where the last fixes show), not the line book", () => {
  const item = mod("Fault history");
  assert.equal(item.href, "/machines");
  assert.notEqual(item.href, mod("Line book").href);
});
