import { test } from "node:test";
import assert from "node:assert/strict";
import { appRoutes, sample } from "../../components/shell/route-list";
import { activeMachineSection, badgeText, MACHINE_SECTION_KEYS, machineSections } from "./tabs";
import { placeOf } from "../lines/hierarchy";
import { activeLineSection, activePlantSection, LINE_SECTION_KEYS, lineSections, plantSections } from "../lines/tabs";

test("line hub: 5 sections, fixed order, sub-pages as in brief 104", () => {
  const s = lineSections("line-a1");
  assert.deepEqual(s.map((x) => x.label), ["Overview", "Run", "Improve", "Plan", "Engineering"]);
  assert.deepEqual(s.map((x) => x.subs.map((p) => p.label)), [
    [],
    ["Live", "Shift report", "Daily meeting", "PMs due"],
    ["KPIs & losses", "Line story", "Improvements", "Simulate", "Ask the line", "Answer accuracy", "Readiness", "Projects", "Adoption"],
    ["Roadmap", "Sourcing", "From the OEM"],
    ["Line main", "Members", "Library", "FMEAs", "DOE", "Designs & fixtures", "SOPs", "Skills", "Safety & quality", "Changes"],
  ]);
  assert.equal(s[0].href, "/lines/line-a1");
  assert.equal(s[1].href, "/lines/line-a1/live", "a section opens on its first sub-page");
  assert.equal(s[4].href, "/lines/line-a1/hub");
  assert.equal(s[4].subs.find((p) => p.key === "safety")!.href, "/lines/line-a1/loto");
  assert.equal(lineSections("l 1")[2].subs[0].href, "/lines/l%201/kpis");
});

test("line hub: active section and sub-page from the URL", () => {
  const a = (p: string) => activeLineSection(p, "line-a1");
  assert.deepEqual(a("/lines/line-a1"), { section: "overview", sub: null });
  assert.deepEqual(a("/lines/line-a1/"), { section: "overview", sub: null });
  assert.deepEqual(a("/lines/line-a1/shift"), { section: "run", sub: "shift" });
  assert.deepEqual(a("/lines/line-a1/story"), { section: "improve", sub: "story" });
  assert.deepEqual(a("/lines/line-a1/kpis"), { section: "improve", sub: "kpis" });
  assert.deepEqual(a("/lines/line-a1/pm"), { section: "run", sub: "pm" });
  assert.deepEqual(a("/lines/line-a1/engineering"), { section: "engineering", sub: "library" });
  assert.deepEqual(a("/lines/line-a1/proposals?id=3"), { section: "improve", sub: "improvements" });
  assert.deepEqual(a("/lines/line-a1/sops/sop-1"), { section: "engineering", sub: "sops" });
  assert.deepEqual(a("/lines/line-a1/loto/audit"), { section: "engineering", sub: "safety" });
  assert.deepEqual(a("/lines/line-a1/oem"), { section: "plan", sub: "oem" });
  assert.equal(a("/lines/other/kpis"), null);
  assert.equal(a("/lines/line-a1x/kpis"), null);
});

test("every existing /lines/[id] route maps to exactly one line section", () => {
  const routes = appRoutes().filter((r) => r.startsWith("/lines/[id]"));
  assert.ok(routes.length >= 16, `found ${routes.length}`);
  for (const r of routes) {
    const hit = activeLineSection(sample(r), "x1");
    assert.ok(hit && LINE_SECTION_KEYS.includes(hit.section), r);
    // Hits that are not the overview name a sub-page of that same section.
    const sec = lineSections("x1").find((s) => s.key === hit!.section)!;
    if (hit!.section !== "overview") assert.ok(sec.subs.some((p) => p.key === hit!.sub), `${r} sub ${hit!.sub}`);
  }
});

test("machine hub: 6 sections with the addendum's sub-pages", () => {
  const s = machineSections("mach-press", "line-a1");
  assert.deepEqual(s.map((x) => x.label), ["Overview", "Performance", "Maintenance & history", "Troubleshoot", "Parts", "Knowledge"]);
  assert.deepEqual(s.map((x) => x.subs.map((p) => p.label)), [
    [],
    ["OEE & downtime", "Live", "Process"],
    ["History", "PM plan", "Work orders", "Incidents", "Downtime log", "LOTO", "PLC changes"],
    ["Ask / fault code", "PLC logic"],
    ["Parts and spares", "Retrofit", "Fixtures", "Quotes"],
    ["Notes", "Manuals", "SOPs", "HMI view"],
  ]);
  const href = Object.fromEntries(s.flatMap((x) => x.subs).map((p) => [p.key, p.href]));
  assert.equal(href.kpis, "/machines/mach-press/performance");
  assert.equal(href.live, "/lines/line-a1/live?machine=mach-press");
  assert.equal(href.pm, "/machines/mach-press/pm");
  assert.equal(href.loto, "/machines/mach-press/loto");
  assert.equal(href.workorders, "/machines/mach-press/work-orders");
  assert.equal(href.fixtures, "/cad?machine=mach-press");
  assert.equal(href.quotes, "/sourcing/new?machine=mach-press&line=line-a1");
  assert.equal(href.sops, "/lines/line-a1/sops");
  assert.equal(href.history, "/machines/mach-press/history");
  assert.equal(href.notes, "/machines/mach-press/knowledge");
  assert.equal(href.hmi, "/hmi/setup/mach-press");
  assert.equal(machineSections("m 1")[1].subs.find((p) => p.key === "live")!.href, "/machines/m%201/performance",
    "without a line, Live falls back to Performance (there is no machine-only live view)");
});

test("machine hub: active section from the URL", () => {
  const a = (p: string) => activeMachineSection(p, "mach-press");
  assert.deepEqual(a("/machines/mach-press"), { section: "overview", sub: null });
  assert.deepEqual(a("/machines/mach-press/performance"), { section: "performance", sub: "kpis" });
  assert.deepEqual(a("/machines/mach-press/process"), { section: "performance", sub: "process" });
  assert.deepEqual(a("/machines/mach-press/pm"), { section: "maintenance", sub: "pm" });
  assert.deepEqual(a("/machines/mach-press/incidents"), { section: "maintenance", sub: "incidents" });
  assert.deepEqual(a("/machines/mach-press/troubleshoot"), { section: "troubleshoot", sub: "ask" });
  assert.deepEqual(a("/machines/mach-press/changes"), { section: "maintenance", sub: "changes" });
  assert.deepEqual(a("/machines/mach-press/downtime"), { section: "maintenance", sub: "downtime" });
  assert.deepEqual(a("/machines/mach-press/knowledge"), { section: "knowledge", sub: "notes" });
  assert.deepEqual(a("/machines/mach-press/retrofit"), { section: "parts", sub: "retrofit" });
  assert.deepEqual(a("/machines/mach-press/manuals"), { section: "knowledge", sub: "manuals" });
  assert.deepEqual(a("/cad?machine=mach-press"), { section: "parts", sub: "fixtures" });
  assert.deepEqual(a("/sourcing/new?machine=mach-press&line=l"), { section: "parts", sub: "quotes" });
  assert.deepEqual(a("/hmi/setup/mach-press"), { section: "knowledge", sub: "hmi" });
  assert.equal(a("/machines/other/process"), null);
});

test("every existing /machines/[id] route maps to exactly one machine section", () => {
  const routes = appRoutes().filter((r) => r.startsWith("/machines/[id]") || r.startsWith("/hmi/"));
  assert.ok(routes.length >= 17, `found ${routes.length}`);
  for (const r of routes) {
    const hit = activeMachineSection(sample(r), "x1");
    assert.ok(hit && MACHINE_SECTION_KEYS.includes(hit.section), r);
    const sec = machineSections("x1", "l1").find((s) => s.key === hit!.section)!;
    if (hit!.section !== "overview") assert.ok(sec.subs.some((p) => p.key === hit!.sub), `${r} sub ${hit!.sub}`);
  }
});

test("plant hub: Overview, Roadmap, Sharing, Add data", () => {
  const s = plantSections("plant-akron");
  assert.deepEqual(s.map((x) => x.label), ["Overview", "Roadmap", "Sharing", "Add data"]);
  assert.equal(s[3].href, "/add-data?plant=plant-akron");
  assert.deepEqual(activePlantSection("/plants/plant-akron/roadmap", "plant-akron"), { section: "roadmap", sub: null });
  assert.deepEqual(activePlantSection("/plants/plant-akron", "plant-akron"), { section: "overview", sub: null });
  assert.equal(activePlantSection("/plants/other", "plant-akron"), null);
});

test("strict hierarchy: every app route maps to exactly one place (plant, line, machine or an app area)", () => {
  const CHROME_FREE = ["/login", "/invite", "/onboarding", "/design", "/oem", "/floor", "/it-review", "/embed", "/try"];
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
  assert.deepEqual(placeOf("/machines/m1/pm"), { level: "machine", id: "m1", section: "maintenance", sub: "pm" });
  assert.deepEqual(placeOf("/cad?machine=m1"), { level: "machine", id: "m1", section: "parts", sub: "fixtures" });
  assert.deepEqual(placeOf("/my-work"), { level: "app", area: "Incidents" });
  assert.deepEqual(placeOf("/plants/p1/sharing"), { level: "plant", id: "p1", section: "sharing", sub: null });
});

test("no hub ever shows more than 6 primary tabs", () => {
  assert.ok(lineSections("l").length <= 6);
  assert.ok(machineSections("m", "l").length <= 6);
  assert.ok(plantSections("p").length <= 6);
});

test("badges only above zero", () => {
  assert.equal(badgeText(0), null);
  assert.equal(badgeText(null), null);
  assert.equal(badgeText(3), "3");
  assert.equal(badgeText(120), "99+");
});
