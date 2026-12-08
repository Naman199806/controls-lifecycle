import { test } from "node:test";
import assert from "node:assert/strict";
import { activeMachineTab, badgeText, machineTabs } from "./tabs";
import { activeLineTab, lineTabs } from "../lines/tabs";

test("machine hub: one tab list, fixed order and labels", () => {
  const tabs = machineTabs("mach-press", "line-a1");
  assert.deepEqual(tabs.map((t) => t.label), ["Overview", "Troubleshoot", "PLC logic", "PLC changes", "Incidents", "Process", "Live", "Retrofit", "Parts (CAD)", "Manuals"]);
  const href = Object.fromEntries(tabs.map((t) => [t.key, t.href]));
  assert.equal(href.overview, "/machines/mach-press");
  assert.equal(href.incidents, "/machines/mach-press/incidents");
  assert.equal(href.live, "/lines/line-a1/live?machine=mach-press");
  assert.equal(href.parts, "/cad?machine=mach-press");
  assert.equal(machineTabs("m 1").find((t) => t.key === "live")!.href, "/machines/m%201/live");
});

test("machine hub: active tab from the path", () => {
  assert.equal(activeMachineTab("/machines/mach-press", "mach-press"), "overview");
  assert.equal(activeMachineTab("/machines/mach-press/", "mach-press"), "overview");
  assert.equal(activeMachineTab("/machines/mach-press/troubleshoot", "mach-press"), "troubleshoot");
  assert.equal(activeMachineTab("/machines/mach-press/process", "mach-press"), "process");
  assert.equal(activeMachineTab("/cad", "mach-press"), "parts");
  assert.equal(activeMachineTab("/machines/other/process", "mach-press"), null);
});

test("badges only above zero", () => {
  assert.equal(badgeText(0), null);
  assert.equal(badgeText(null), null);
  assert.equal(badgeText(3), "3");
  assert.equal(badgeText(120), "99+");
});

test("line hub: one tab per line module, Ask last", () => {
  assert.deepEqual(lineTabs("line-a1").map((t) => [t.label, t.href]), [
    ["Machines", "/lines/line-a1"], ["KPIs", "/lines/line-a1/kpis"], ["Live", "/lines/line-a1/live"],
    ["Shift", "/lines/line-a1/shift"], ["Meeting", "/lines/line-a1/meeting"],
    ["Improvements", "/lines/line-a1/proposals"], ["Simulate", "/lines/line-a1/simulate"],
    ["Maintenance", "/lines/line-a1/pm"], ["SOPs", "/lines/line-a1/sops"], ["Skills", "/lines/line-a1/skills"],
    ["Roadmap", "/lines/line-a1/roadmap"], ["Sourcing", "/lines/line-a1/sourcing"],
    ["Safety & quality", "/lines/line-a1/loto"], ["From the OEM", "/lines/line-a1/oem"], ["Ask", "/lines/line-a1/ask"],
  ]);
  assert.equal(activeLineTab("/lines/line-a1/pm", "line-a1"), "maintenance");
  assert.equal(activeLineTab("/lines/line-a1/loto", "line-a1"), "safety");
  assert.equal(activeLineTab("/lines/line-a1", "line-a1"), "machines");
  assert.equal(activeLineTab("/lines/line-a1/proposals", "line-a1"), "improvements");
  assert.equal(activeLineTab("/lines/line-a1/ask", "line-a1"), "ask");
  assert.equal(activeLineTab("/lines/other/kpis", "line-a1"), null);
});
