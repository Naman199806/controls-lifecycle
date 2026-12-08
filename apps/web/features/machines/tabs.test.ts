import { test } from "node:test";
import assert from "node:assert/strict";
import { activeMachineTab, badgeText, machineTabs } from "./tabs";
import { activeLineTab, lineTabs } from "../lines/tabs";

test("machine hub: one tab list, fixed order and labels", () => {
  const tabs = machineTabs("mach-press", "line-a1");
  assert.deepEqual(tabs.map((t) => t.label), ["Overview", "Troubleshoot", "PLC logic", "Incidents", "Process", "Live", "Retrofit", "Parts (CAD)", "Manuals"]);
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

test("line hub: Machines, KPIs, Live, Improvements, Ask", () => {
  assert.deepEqual(lineTabs("line-a1").map((t) => [t.label, t.href]), [
    ["Machines", "/lines/line-a1"], ["KPIs", "/lines/line-a1/kpis"], ["Live", "/lines/line-a1/live"],
    ["Improvements", "/lines/line-a1/proposals"], ["Ask", "/lines/line-a1/ask"],
  ]);
  assert.equal(activeLineTab("/lines/line-a1", "line-a1"), "machines");
  assert.equal(activeLineTab("/lines/line-a1/proposals", "line-a1"), "improvements");
  assert.equal(activeLineTab("/lines/line-a1/ask", "line-a1"), "ask");
  assert.equal(activeLineTab("/lines/other/kpis", "line-a1"), null);
});
