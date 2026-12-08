import { test } from "node:test";
import assert from "node:assert/strict";
import { appRoutes, sample } from "../../components/shell/route-list";
import { activeMachineSection, badgeText, MACHINE_SECTION_KEYS, machineSections } from "./tabs";
import { activeLineSection, LINE_SECTION_KEYS, lineSections } from "../lines/tabs";

test("line hub: 5 sections, fixed order, sub-pages as in the brief", () => {
  const s = lineSections("line-a1");
  assert.deepEqual(s.map((x) => x.label), ["Overview", "Run", "Improve", "Maintain", "Plan"]);
  assert.deepEqual(s.map((x) => x.subs.map((p) => p.label)), [
    [],
    ["Live", "Shift report", "Daily meeting"],
    ["Losses & KPIs", "Improvements", "Simulate", "Ask the line"],
    ["Maintenance plan", "SOPs", "Skills", "Safety & quality"],
    ["Roadmap", "Sourcing", "From the OEM"],
  ]);
  assert.equal(s[0].href, "/lines/line-a1");
  assert.equal(s[1].href, "/lines/line-a1/live", "a section opens on its first sub-page");
  assert.equal(s[3].subs.find((p) => p.key === "safety")!.href, "/lines/line-a1/loto");
  assert.equal(lineSections("l 1")[2].subs[0].href, "/lines/l%201/kpis");
});

test("line hub: active section and sub-page from the URL", () => {
  const a = (p: string) => activeLineSection(p, "line-a1");
  assert.deepEqual(a("/lines/line-a1"), { section: "overview", sub: null });
  assert.deepEqual(a("/lines/line-a1/"), { section: "overview", sub: null });
  assert.deepEqual(a("/lines/line-a1/shift"), { section: "run", sub: "shift" });
  assert.deepEqual(a("/lines/line-a1/proposals?id=3"), { section: "improve", sub: "improvements" });
  assert.deepEqual(a("/lines/line-a1/pm"), { section: "maintain", sub: "maintenance" });
  assert.deepEqual(a("/lines/line-a1/sops/sop-1"), { section: "maintain", sub: "sops" });
  assert.deepEqual(a("/lines/line-a1/loto/audit"), { section: "maintain", sub: "safety" });
  assert.deepEqual(a("/lines/line-a1/oem"), { section: "plan", sub: "oem" });
  assert.equal(a("/lines/other/kpis"), null);
  assert.equal(a("/lines/line-a1x/kpis"), null);
});

test("every existing /lines/[id] route maps to exactly one line section", () => {
  const routes = appRoutes().filter((r) => r.startsWith("/lines/[id]"));
  assert.ok(routes.length >= 15, `found ${routes.length}`);
  for (const r of routes) {
    const hit = activeLineSection(sample(r), "x1");
    assert.ok(hit && LINE_SECTION_KEYS.includes(hit.section), r);
    // Hits that are not the overview name a sub-page of that same section.
    const sec = lineSections("x1").find((s) => s.key === hit!.section)!;
    if (hit!.section !== "overview") assert.ok(sec.subs.some((p) => p.key === hit!.sub), `${r} sub ${hit!.sub}`);
  }
});

test("machine hub: 5 sections with the brief's sub-pages", () => {
  const s = machineSections("mach-press", "line-a1");
  assert.deepEqual(s.map((x) => x.label), ["Overview", "Troubleshoot", "Data", "Parts", "Docs"]);
  assert.deepEqual(s.map((x) => x.subs.map((p) => p.label)), [
    [],
    ["Ask / fault code", "Incidents", "PLC logic"],
    ["Process", "Live", "PLC changes"],
    ["Parts and spares", "Retrofit", "Fixtures"],
    ["Manuals", "SOPs", "HMI view setup"],
  ]);
  const href = Object.fromEntries(s.flatMap((x) => x.subs).map((p) => [p.key, p.href]));
  assert.equal(href.live, "/lines/line-a1/live?machine=mach-press");
  assert.equal(href.fixtures, "/cad?machine=mach-press");
  assert.equal(href.sops, "/lines/line-a1/sops");
  assert.equal(href.hmi, "/hmi/setup/mach-press");
  assert.equal(href.incidents, "/machines/mach-press/incidents");
  assert.equal(machineSections("m 1")[2].subs.find((p) => p.key === "live")!.href, "/machines/m%201/process",
    "without a line, Live falls back to Process (there is no machine-only live view)");
});

test("machine hub: active section from the URL", () => {
  const a = (p: string) => activeMachineSection(p, "mach-press");
  assert.deepEqual(a("/machines/mach-press"), { section: "overview", sub: null });
  assert.deepEqual(a("/machines/mach-press/troubleshoot"), { section: "troubleshoot", sub: "ask" });
  assert.deepEqual(a("/machines/mach-press/fault-trace"), { section: "troubleshoot", sub: "logic" });
  assert.deepEqual(a("/machines/mach-press/changes"), { section: "data", sub: "changes" });
  assert.deepEqual(a("/machines/mach-press/retrofit"), { section: "parts", sub: "retrofit" });
  assert.deepEqual(a("/machines/mach-press/manuals"), { section: "docs", sub: "manuals" });
  assert.deepEqual(a("/cad?machine=mach-press"), { section: "parts", sub: "fixtures" });
  assert.deepEqual(a("/hmi/setup/mach-press"), { section: "docs", sub: "hmi" });
  assert.equal(a("/machines/other/process"), null);
});

test("every existing /machines/[id] route maps to exactly one machine section", () => {
  const routes = appRoutes().filter((r) => r.startsWith("/machines/[id]") || r === "/hmi/setup/[machineId]");
  assert.ok(routes.length >= 8, `found ${routes.length}`);
  for (const r of routes) {
    const hit = activeMachineSection(sample(r), "x1");
    assert.ok(hit && MACHINE_SECTION_KEYS.includes(hit.section), r);
  }
});

test("no hub ever shows more than 6 primary tabs", () => {
  assert.ok(lineSections("l").length <= 6);
  assert.ok(machineSections("m", "l").length <= 6);
});

test("badges only above zero", () => {
  assert.equal(badgeText(0), null);
  assert.equal(badgeText(null), null);
  assert.equal(badgeText(3), "3");
  assert.equal(badgeText(120), "99+");
});
