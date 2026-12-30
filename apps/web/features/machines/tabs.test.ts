import { test } from "node:test";
import assert from "node:assert/strict";
import { appRoutes, sample } from "../../components/shell/route-list";
import { activeMachineSection, badgeText, MACHINE_SECTION_KEYS, machineDestinations, machineMore, machineSections } from "./tabs";
import { placeOf } from "../lines/hierarchy";
import { activeLineSection, activePlantSection, LINE_SECTION_KEYS, lineDestinations, lineTabHidden, lineMore, lineSections, plantSections } from "../lines/tabs";

test("line: six tabs (Overview, Equipment, Work, Improve, Handover, Line main), pills as in brief 143/178", () => {
  const s = lineSections("line-a1");
  assert.deepEqual(s.map((x) => x.label), ["Overview", "Equipment", "Work", "Improve", "Handover", "Line main"]);
  assert.deepEqual(s.map((x) => x.subs.map((p) => p.label)), [
    [], ["Equipment", "Line map", "3D view"], ["All work", "PM plan"], ["KPIs and losses", "Weekly review", "KPI check", "Projects", "Changeovers", "Changes", "Ideas to improve", "Line story", "Adoption"], [], [],
  ]);
  assert.deepEqual(s.map((x) => x.href), ["/lines/line-a1", "/lines/line-a1/equipment", "/lines/line-a1/work", "/lines/line-a1/kpis", "/lines/line-a1/shift", "/lines/line-a1/hub"]);
  assert.equal(lineSections("l 1")[3].subs[0].href, "/lines/l%201/kpis");
});

test("line: everything else sits under one grouped More menu, one click away", () => {
  const m = lineMore("line-a1");
  assert.deepEqual(m.map((g) => g.label), ["Run the shift", "What the line knows", "Safety and people", "Plan and buy", "Check the setup"]);
  const labels = m.flatMap((g) => g.items.map((p) => p.label));
  for (const want of ["Library", "FMEAs", "DOE", "Designs and fixtures", "SOPs", "Skills", "Safety and quality", "Roadmap", "Sourcing", "From the OEM",
    "Simulate", "Readiness", "Answer accuracy", "Members", "Live"]) assert.ok(labels.includes(want), want);
  const href = Object.fromEntries(m.flatMap((g) => g.items).map((p) => [p.key, p.href]));
  assert.equal(href.safety, "/lines/line-a1/loto");
  assert.equal(href.library, "/lines/line-a1/engineering");
  assert.equal(lineSections("line-a1")[5].href, "/lines/line-a1/hub");
  const keys = [...s(lineSections("x")), ...m.flatMap((g) => g.items.map((p) => p.key))];
  assert.equal(new Set(keys).size, keys.length, "every page in exactly one place");
  function s(secs: ReturnType<typeof lineSections>) { return secs.flatMap((x) => x.subs.map((p) => p.key)); }
});

test("line: active tab, pill or More item from the URL", () => {
  const a = (p: string) => activeLineSection(p, "line-a1");
  assert.deepEqual(a("/lines/line-a1"), { section: "overview", sub: null });
  assert.deepEqual(a("/lines/line-a1/"), { section: "overview", sub: null });
  assert.deepEqual(a("/lines/line-a1/equipment?machine=m1"), { section: "equipment", sub: "equipment" });
  assert.deepEqual(a("/lines/line-a1/map?kiosk=1"), { section: "equipment", sub: "map" });
  assert.deepEqual(a("/lines/line-a1/work"), { section: "work", sub: "work" });
  assert.deepEqual(a("/lines/line-a1/pm"), { section: "work", sub: "pm" });
  assert.deepEqual(a("/lines/line-a1/kpis"), { section: "improve", sub: "kpis" });
  assert.deepEqual(a("/lines/line-a1/review?week=2026-12-07"), { section: "improve", sub: "review" });
  assert.deepEqual(a("/lines/line-a1/projects/p1"), { section: "improve", sub: "projects" });
  assert.deepEqual(a("/lines/line-a1/changes/new"), { section: "improve", sub: "changes" });
  assert.deepEqual(a("/lines/line-a1/proposals?id=3"), { section: "improve", sub: "improvements" });
  assert.deepEqual(a("/lines/line-a1/shift"), { section: "handover", sub: null });
  assert.deepEqual(a("/lines/line-a1/meeting"), { section: "handover", sub: null });
  assert.deepEqual(a("/lines/line-a1/hub/stewards"), { section: "hub", sub: null });
  assert.deepEqual(a("/lines/line-a1/engineering"), { section: "more", sub: "library" });
  assert.deepEqual(a("/lines/line-a1/engineering/fmea/f1"), { section: "more", sub: "fmea" });
  assert.deepEqual(a("/lines/line-a1/sops/sop-1"), { section: "more", sub: "sops" });
  assert.deepEqual(a("/lines/line-a1/loto/audit"), { section: "more", sub: "safety" });
  assert.deepEqual(a("/lines/line-a1/oem"), { section: "more", sub: "oem" });
  assert.equal(a("/lines/other/kpis"), null);
  assert.equal(a("/lines/line-a1x/kpis"), null);
});

test("every existing /lines/[id] route maps to exactly one tab or More item (no URL was removed)", () => {
  const routes = appRoutes().filter((r) => r.startsWith("/lines/[id]"));
  assert.ok(routes.length >= 38, `found ${routes.length}`);
  const more = lineMore("x1").flatMap((g) => g.items);
  for (const r of routes) {
    const hit = activeLineSection(sample(r), "x1");
    assert.ok(hit && [...LINE_SECTION_KEYS, "more"].includes(hit.section), r);
    if (hit!.section === "more") { assert.ok(more.some((p) => p.key === hit!.sub), `${r} more ${hit!.sub}`); continue; }
    const sec = lineSections("x1").find((s) => s.key === hit!.section)!;
    if (sec.subs.length) assert.ok(sec.subs.some((p) => p.key === hit!.sub), `${r} sub ${hit!.sub}`);
  }
});

test("machine: four tabs (Now, Record, Parts and documents, History)", () => {
  const s = machineSections("mach-press", "line-a1");
  assert.deepEqual(s.map((x) => x.label), ["Now", "Record", "Parts and documents", "History"]);
  assert.deepEqual(s.map((x) => x.subs.map((p) => p.label)), [[], [], ["Parts and spares", "PLC program", "Manuals"], []]);
  assert.deepEqual(s.map((x) => x.href), ["/machines/mach-press", "/machines/mach-press/record", "/machines/mach-press/parts", "/machines/mach-press/history"]);
  assert.equal(s[2].subs[1].href, "/machines/mach-press/devices");
});

test("machine: the other pages are in its grouped More menu", () => {
  const m = machineMore("mach-press", "line-a1");
  assert.deepEqual(m.map((g) => g.label), ["Fix a fault", "Performance", "Maintenance", "Upgrade and buy", "On the floor"]);
  const href = Object.fromEntries(m.flatMap((g) => g.items).map((p) => [p.key, p.href]));
  assert.equal(href.logic, "/machines/mach-press/fault-trace");
  assert.equal(href.process, "/machines/mach-press/process");
  assert.equal(href.retrofit, "/machines/mach-press/retrofit");
  assert.equal(href.loto, "/machines/mach-press/loto");
  assert.equal(href.kpis, "/machines/mach-press/performance");
  assert.equal(href.notes, "/machines/mach-press/knowledge");
  assert.equal(href.live, "/lines/line-a1/live?machine=mach-press");
  assert.equal(href.fixtures, "/cad?machine=mach-press");
  assert.equal(href.quotes, "/sourcing/new?machine=mach-press&line=line-a1");
  assert.equal(href.sops, "/lines/line-a1/sops");
  assert.equal(href.hmi, "/hmi/setup/mach-press");
  assert.equal(machineMore("m 1").flatMap((g) => g.items).find((p) => p.key === "live")!.href, "/machines/m%201/performance",
    "without a line, Live falls back to Performance (there is no machine-only live view)");
});

test("machine: active tab or More item from the URL", () => {
  const a = (p: string) => activeMachineSection(p, "mach-press");
  assert.deepEqual(a("/machines/mach-press"), { section: "now", sub: null });
  assert.deepEqual(a("/machines/mach-press/record"), { section: "record", sub: null });
  assert.deepEqual(a("/machines/mach-press/record#record-documents"), { section: "record", sub: null });
  assert.deepEqual(a("/machines/mach-press/parts"), { section: "parts", sub: "spares" });
  assert.deepEqual(a("/machines/mach-press/devices"), { section: "parts", sub: "program" });
  assert.deepEqual(a("/machines/mach-press/manuals"), { section: "parts", sub: "manuals" });
  assert.deepEqual(a("/machines/mach-press/history"), { section: "history", sub: null });
  assert.deepEqual(a("/machines/mach-press/performance"), { section: "more", sub: "kpis" });
  assert.deepEqual(a("/machines/mach-press/troubleshoot"), { section: "more", sub: "ask" });
  assert.deepEqual(a("/machines/mach-press/fault-trace"), { section: "more", sub: "logic" });
  assert.deepEqual(a("/machines/mach-press/pm"), { section: "more", sub: "pm" });
  assert.deepEqual(a("/cad?machine=mach-press"), { section: "more", sub: "fixtures" });
  assert.deepEqual(a("/sourcing/new?machine=mach-press&line=l"), { section: "more", sub: "quotes" });
  assert.deepEqual(a("/hmi/setup/mach-press"), { section: "more", sub: "hmi" });
  assert.equal(a("/machines/other/process"), null);
});

test("every existing /machines/[id] route maps to exactly one tab or More item", () => {
  const routes = appRoutes().filter((r) => r.startsWith("/machines/[id]") || r.startsWith("/hmi/"));
  assert.ok(routes.length >= 18, `found ${routes.length}`);
  const more = machineMore("x1", "l1").flatMap((g) => g.items);
  for (const r of routes) {
    const hit = activeMachineSection(sample(r), "x1");
    assert.ok(hit && [...MACHINE_SECTION_KEYS, "more"].includes(hit.section), r);
    if (hit!.section === "more") { assert.ok(more.some((p) => p.key === hit!.sub), `${r} more ${hit!.sub}`); continue; }
    const sec = machineSections("x1", "l1").find((s) => s.key === hit!.section)!;
    if (sec.subs.length) assert.ok(sec.subs.some((p) => p.key === hit!.sub), `${r} sub ${hit!.sub}`);
  }
});

test("search lists every line and machine page, More ones included", () => {
  const d = lineDestinations("l1");
  assert.ok(d.some((x) => x.label === "FMEAs" && x.section === "More › What the line knows"));
  assert.ok(d.some((x) => x.label === "Equipment" && x.href === "/lines/l1/equipment"));
  const m = machineDestinations("m1", "l1");
  assert.ok(m.some((x) => x.label === "PLC logic" && x.section === "More › Fix a fault"));
  assert.ok(m.some((x) => x.label === "Machine now" && x.href === "/machines/m1"));
});

test("plant hub: Overview, Map, KPIs, Roadmap, Sharing, Add data", () => {
  const s = plantSections("plant-akron");
  assert.deepEqual(s.map((x) => x.label), ["Overview", "Map", "KPIs", "Roadmap", "Sharing", "Add data"]);
  assert.equal(s[5].href, "/add-data?plant=plant-akron");
  assert.deepEqual(activePlantSection("/plants/plant-akron/map", "plant-akron"), { section: "map", sub: null });
  assert.deepEqual(activePlantSection("/plants/plant-akron/roadmap", "plant-akron"), { section: "roadmap", sub: null });
  assert.deepEqual(activePlantSection("/plants/plant-akron", "plant-akron"), { section: "overview", sub: null });
  assert.equal(activePlantSection("/plants/other", "plant-akron"), null);
});

test("strict hierarchy: every app route maps to exactly one place (plant, line, machine or an app area)", () => {
  const CHROME_FREE = ["/login", "/invite", "/onboarding", "/design", "/oem", "/floor", "/it-review", "/embed", "/screen", "/try", "/unsubscribe", "/trust", "/before-visit"];
  for (const r of appRoutes()) {
    const path = sample(r);
    const place = placeOf(path);
    if (CHROME_FREE.some((n) => path === n || path.startsWith(`${n}/`))) { assert.equal(place, null, r); continue; }
    assert.ok(place, `${r} has no place`);
    if (r.startsWith("/plants/[id]")) assert.equal(place.level, "plant", r);
    if (r.startsWith("/lines/[id]")) assert.equal(place.level, "line", r);
    if (r.startsWith("/machines/[id]") || r.startsWith("/hmi/")) assert.equal(place.level, "machine", r);
  }
  // Machine-specific tools never sit on a line: PM plans, machine KPIs, incidents and LOTO of one machine.
  assert.deepEqual(placeOf("/machines/m1/pm"), { level: "machine", id: "m1", section: "more", sub: "pm" });
  assert.deepEqual(placeOf("/cad?machine=m1"), { level: "machine", id: "m1", section: "more", sub: "fixtures" });
  assert.deepEqual(placeOf("/lines/l1/work"), { level: "line", id: "l1", section: "work", sub: "work" });
  assert.deepEqual(placeOf("/my-work"), { level: "app", area: "Incidents" });
  assert.deepEqual(placeOf("/plants/p1/sharing"), { level: "plant", id: "p1", section: "sharing", sub: null });
});

test("brief 143: a line shows 6 tabs (brief 178), a machine 4 (brief 197), a plant at most 6", () => {
  assert.equal(lineSections("l").length, 6);
  assert.equal(machineSections("m", "l").length, 4);
  assert.ok(plantSections("p").length <= 6);
});

test("badges only above zero", () => {
  assert.equal(badgeText(0), null);
  assert.equal(badgeText(null), null);
  assert.equal(badgeText(3), "3");
  assert.equal(badgeText(120), "99+");
});

test("brief 183: each role sees its line tabs and More groups; admins and no role see all", () => {
  const tabs = (v?: Parameters<typeof lineSections>[1]) => lineSections("l1", v).map((s) => s.key);
  assert.equal(tabs().length, 6);
  assert.equal(tabs({ role: "manager", admin: false }).includes("work"), false);
  assert.equal(tabs({ role: "maintenance", admin: false }).includes("improve"), false);
  assert.equal(tabs({ role: "line-owner", admin: false }).length, 6);
  assert.equal(tabs({ role: "manager", admin: true }).length, 6);
  const groups = (v?: Parameters<typeof lineMore>[1]) => lineMore("l1", v).map((g) => g.label);
  assert.equal(groups().length, 5);
  assert.equal(groups({ role: "maintenance", admin: false }).includes("Plan and buy"), false);
  assert.equal(groups({ role: "manager", admin: false }).includes("Run the shift"), false);
  assert.equal(groups({ role: "line-owner", admin: false }).includes("Check the setup"), false);
  assert.equal(groups({ role: "line-owner", admin: true }).includes("Check the setup"), true);
  // search follows the same rule
  assert.equal(lineDestinations("l1", { role: "manager", admin: false }).some((d) => d.label === "Simulate"), false);
  assert.equal(lineDestinations("l1").some((d) => d.label === "Simulate"), true);
  // hidden is not blocked: the page maps to its tab and is flagged
  assert.equal(lineTabHidden("/lines/l1/work", "l1", { role: "manager", admin: false }), true);
  assert.equal(lineTabHidden("/lines/l1/work", "l1", { role: "maintenance", admin: false }), false);
  assert.equal(lineTabHidden("/lines/l1/simulate", "l1", { role: "line-owner", admin: false }), true);
});
