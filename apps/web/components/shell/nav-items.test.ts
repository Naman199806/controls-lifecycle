import { test } from "node:test";
import assert from "node:assert/strict";
import { readdirSync, statSync } from "node:fs";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { appRoutes, sample } from "./route-list";
import {
  activeItem, focusKeep, isActive, NAV_GROUPS, NAV_ITEMS, NAV_SECTIONS, navGroups, PHONE_BAR, phoneBar, pendingLabel,
  moduleHref, PUBLIC_FOLDERS, SECTION_ITEMS, sectionItem, sectionOf, sidebarSections,
} from "./nav-items";

const mod = (label: string) => SECTION_ITEMS.find((i) => i.label === label)!;

/* ---------- Brief 162: sections ---------- */

test("sections: Home alone on top, then six sections in the brief's order and names", () => {
  assert.equal(SECTION_ITEMS[0].label, "Home");
  assert.deepEqual(NAV_SECTIONS.map((s) => s.label), ["Plant", "Maintenance", "Improve", "Parts", "Data", "Admin"]);
  assert.deepEqual(NAV_SECTIONS.map((s) => s.items.map((i) => i.label)), [
    ["Plants and lines", "Machines", "Floor view", "Walkdown", "HMI screens", "Voice notes"],
    ["Work orders", "Incidents", "My work", "Capture a fix"],
    ["Review", "Alerts", "Reports", "Use cases", "ROI"],
    ["Find a part", "Spares", "Installed base", "Sourcing", "Fixtures and brackets"],
    ["Add data", "Move from another system"],
    ["Settings", "Admin", "IT review"],
  ]);
  assert.equal(mod("Review").badge, "review");
  assert.equal(mod("Alerts").badge, "alerts");
  const labels = SECTION_ITEMS.map((i) => i.label);
  assert.equal(new Set(labels).size, labels.length, "a module is in one section only");
});

test("each module lights up on its own pages and the `also` ones, not look-alikes", () => {
  assert.equal(sectionItem("/plants/plant-akron")?.label, "Plants and lines");
  assert.equal(sectionItem("/lines/line-a1/pm")?.label, "Plants and lines");
  assert.equal(sectionItem("/machines/mach-press/history")?.label, "Machines");
  assert.equal(sectionItem("/work-orders/stops")?.label, "Work orders");
  assert.equal(sectionItem("/devices/ENET_1")?.label, "Installed base");
  assert.equal(sectionItem("/import/assets")?.label, "Add data");
  assert.equal(sectionItem("/upload")?.label, "Add data");
  assert.equal(sectionItem("/settings/plan")?.label, "Settings");
  assert.equal(sectionItem("/admin/go-live")?.label, "Admin");
  assert.equal(sectionItem("/it-review/tok-1")?.label, "IT review");
  assert.equal(sectionItem("/me/alerts")?.label, "Alerts");
  assert.equal(sectionItem("/walkdown?machine=m1")?.label, "Walkdown");
  assert.equal(sectionItem("/review/")?.label, "Review");
  assert.equal(sectionItem("/")?.label, "Home");
  assert.equal(sectionItem("/linesX"), null);
  assert.equal(sectionItem("/login"), null);
  assert.equal(sectionOf("/work-orders/stops"), "maintenance");
  assert.equal(sectionOf("/roi"), "improve");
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
    const hits = SECTION_ITEMS.filter((i) => isActive(i, path));
    const pub = PUBLIC_FOLDERS.includes(path.split("/")[1]);
    assert.ok(pub ? hits.length <= 1 : hits.length === 1, `${r} -> ${hits.map((h) => h.label).join(", ") || "nothing"}`);
  }
});

test("every module link opens a real page", () => {
  const pages = new Set(appRoutes());
  for (const i of SECTION_ITEMS) {
    assert.ok(pages.has(i.href), `${i.label}: ${i.href} has no page.tsx`);
    if (i.lineHref) assert.ok(pages.has(`/lines/[id]${i.lineHref}`), `${i.label}: /lines/[id]${i.lineHref} has no page.tsx`);
  }
  // no /machines or /hmi list page: they open the known line's Equipment list, else the line picker
  assert.equal(moduleHref(mod("Machines"), "line a1"), "/lines/line%20a1/equipment");
  assert.equal(moduleHref(mod("HMI screens"), null), "/lines");
  assert.equal(moduleHref(mod("Work orders"), "line-a1"), "/work-orders");
});

test("Admin hides only for people known not to be admins; an empty section is hidden", () => {
  assert.deepEqual(sidebarSections().map((s) => s.key), ["plant", "maintenance", "improve", "parts", "data", "admin"]);
  assert.deepEqual(sidebarSections({ admin: null }).at(-1)?.key, "admin");
  assert.equal(sidebarSections({ admin: false }).some((s) => s.key === "admin"), false);
  const onlyParts = sidebarSections({ keep: (i) => i.href === "/spares" });
  assert.deepEqual(onlyParts.map((s) => [s.key, s.items.map((i) => i.label)]), [["parts", ["Spares"]]]);
});

test("pilot focus trims modules, not sections: the five are not repeated, a section left empty hides", () => {
  const five = [
    { href: "/", label: "Home", icon: "home" as const },
    { href: "/incidents", label: "Stops", icon: "incidents" as const, also: ["/my-work"] },
    { href: "/lines/line-a1/hub", label: "Line main", icon: "lines" as const },
    { href: "/settings/plan", label: "Results", icon: "reports" as const },
    { href: "/review", label: "Review", icon: "review" as const, also: ["/workspace"] },
  ];
  // what focus keeps under More for a maintenance tech: My work, Find a part, Spares
  const more = navGroups("maintenance", { admin: false }).flatMap((g) => g.items).filter((i) => !five.some((f) => f.href === i.href));
  const s = sidebarSections({ admin: false, keep: focusKeep(five, more) });
  // My work is under Stops (one of the five); Find a part keeps Installed base, as it did under More
  assert.deepEqual(s.map((x) => [x.label, x.items.map((i) => i.label)]), [["Parts", ["Find a part", "Spares", "Installed base"]]]);
  // engineer: Incidents and Review are among the five, so they leave their sections; Admin stays for admins
  const engMore = navGroups("engineer", { admin: true }).flatMap((g) => g.items).filter((i) => !five.some((f) => f.href === i.href));
  const eng = sidebarSections({ admin: true, keep: focusKeep(five, engMore) });
  const all = eng.flatMap((x) => x.items.map((i) => i.label));
  for (const gone of ["Incidents", "My work", "Review", "IT review"]) assert.equal(all.includes(gone), false, gone);
  for (const kept of ["Plants and lines", "Work orders", "Alerts", "Spares", "Add data", "Settings"]) assert.ok(all.includes(kept), kept);
  assert.ok(eng.every((x) => x.items.length > 0));
});

/* ---------- Brief 103/104 groups: kept for focus, search, breadcrumbs ---------- */

const item = (label: string) => NAV_ITEMS.find((i) => i.label === label)!;

test("legacy groups are unchanged (pilot focus, search and breadcrumbs read them)", () => {
  assert.deepEqual(NAV_GROUPS.map((g) => g.items.map((i) => i.label)), [
    ["Home", "Lines", "Incidents", "Review", "Alerts"],
    ["Spares", "Find a part", "Sourcing", "Fixtures and brackets"],
    ["Add data"],
    ["Settings"],
  ]);
  assert.equal(isActive(item("Home"), "/"), true);
  assert.equal(isActive(item("Lines"), "/machines/mach-filler"), true);
  assert.equal(activeItem("/capture")?.label, "Add data");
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
  assert.deepEqual(labels(navGroups("manager", { admin: false })), [["Home", "Lines", "Incidents", "Reports"]]);
  assert.deepEqual(labels(navGroups("maintenance", { admin: false })), [["My work", "Incidents"], ["Find a part", "Spares"]]);
  assert.deepEqual(navGroups(null), NAV_GROUPS);
});
