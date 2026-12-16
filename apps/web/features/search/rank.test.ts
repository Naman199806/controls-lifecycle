import { test } from "node:test";
import assert from "node:assert/strict";
import { pageEntries, rankSearch, type SearchItem } from "./rank";

const items: SearchItem[] = [
  { kind: "machine", label: "Cap press", sublabel: "Filler line 1", href: "/machines/mach-press" },
  { kind: "machine", label: "Filler PLC cell", sublabel: "Filler line 1", href: "/machines/mach-filler" },
  { kind: "line", label: "Filler line 1", sublabel: "Akron Assembly", href: "/lines/line-a1" },
  { kind: "plant", label: "Akron Assembly", href: "/plants/plant-akron" },
  { kind: "catalog", label: "22F-D013N104", sublabel: "Cap press", href: "/devices/d1" },
  { kind: "catalog", label: "1756-L83E", sublabel: "Filler PLC cell", href: "/devices/d2" },
  { kind: "fault", label: "E-415", sublabel: "Cap jam: spindle torque high", href: "/machines/mach-press/troubleshoot" },
  { kind: "incident", label: "Cap jam on night shift", href: "/incidents/i1" },
  { kind: "page", label: "Shift report", sublabel: "Line › Run", href: "/lines/line-a1/shift", keywords: ["handover"] },
  { kind: "page", label: "Roadmap", sublabel: "Line › Plan", href: "/lines/line-a1/roadmap", keywords: ["obsolescence", "capex"] },
];

const labels = (q: string, o?: Parameters<typeof rankSearch>[2]) => rankSearch(items, q, o).map((r) => r.label);

test("empty query returns nothing", () => {
  assert.deepEqual(labels(""), []);
  assert.deepEqual(labels("   "), []);
});

test("exact beats prefix beats word prefix beats substring", () => {
  assert.equal(labels("cap press")[0], "Cap press");
  const cap = labels("cap");
  assert.ok(cap.indexOf("Cap press") < cap.indexOf("Cap jam on night shift") || cap[0] === "Cap press");
  assert.ok(cap.includes("22F-D013N104"), "sublabel matches still show");
  assert.equal(cap.at(-1), "22F-D013N104", "a sublabel-only match ranks below label matches");
});

test("catalog numbers match without punctuation and case", () => {
  assert.equal(labels("22fd013")[0], "22F-D013N104");
  assert.equal(labels("1756 l83")[0], "1756-L83E");
});

test("fault codes match as typed on the HMI", () => {
  assert.equal(labels("e415")[0], "E-415");
  assert.equal(labels("E-415")[0], "E-415");
});

test("pages are found by name and keyword", () => {
  assert.equal(labels("shift report")[0], "Shift report");
  assert.equal(labels("handover")[0], "Shift report");
  assert.equal(labels("roadmap")[0], "Roadmap");
});

test("all words must match somewhere", () => {
  assert.deepEqual(labels("cap zebra"), []);
  assert.equal(labels("filler 1")[0], "Filler line 1");
});

test("caps per kind and overall", () => {
  const many: SearchItem[] = Array.from({ length: 30 }, (_, i) => ({ kind: "machine", label: `Pump ${i}`, href: `/m/${i}` }));
  assert.equal(rankSearch(many, "pump", { perKind: 5 }).length, 5);
  assert.equal(rankSearch(many, "pump", { perKind: 50, limit: 12 }).length, 12);
});

test("ties keep a stable, readable order: kind priority, then shorter label", () => {
  const tie: SearchItem[] = [
    { kind: "incident", label: "Press", href: "/i" },
    { kind: "machine", label: "Press", href: "/m" },
    { kind: "page", label: "Press", href: "/p" },
  ];
  assert.deepEqual(rankSearch(tie, "press").map((r) => r.kind), ["page", "machine", "incident"]);
});

test("page entries: every sidebar item and every line and machine section, scoped to the current line", () => {
  const withLine = pageEntries({ lineId: "line-a1", machineId: "mach-press" });
  const find = (label: string) => withLine.find((p) => p.label === label);
  assert.equal(find("Shift report")!.href, "/lines/line-a1/shift");
  assert.equal(find("Connect data")!.href, "/add-data");
  assert.equal(find("Tickets")!.href, "/tickets");
  assert.equal(find("Changeovers")!.href, "/lines/line-a1/changeovers");
  assert.equal(find("PLC logic")!.href, "/machines/mach-press/fault-trace");
  assert.ok(find("Upload files"), "Add data cards are searchable");
  const noLine = pageEntries({});
  assert.equal(noLine.find((p) => p.label === "Shift report")!.href, "/lines", "without a line, line pages open the line picker");
  assert.equal(noLine.some((p) => p.label === "PLC logic"), false, "machine pages need a machine");
  assert.equal(new Set(withLine.map((p) => `${p.label}|${p.href}`)).size, withLine.length, "no duplicates");
});

test("brief 183: pages outside the role are not listed; no role lists them all", () => {
  const labels = (view?: Parameters<typeof pageEntries>[1]) => pageEntries({ lineId: "l1" }, view).map((p) => p.label);
  assert.equal(labels().includes("Spares"), true);
  assert.equal(labels({ role: "manager", admin: false }).includes("Spares"), false);
  assert.equal(labels({ role: "manager", admin: false }).includes("Reports"), true);
  assert.equal(labels({ role: "manager", admin: false }).includes("Simulate"), false);
  assert.equal(labels({ role: "manager", admin: true }).includes("Settings"), true);
});

test("brief 231: search finds every page the person can open, and no other", () => {
  const labels = (can: (k: string) => boolean) => pageEntries({}, { role: "manager", admin: false }, can).map((p) => p.label);
  assert.equal(labels(() => true).includes("Parts"), true, "a page outside the role is still found");
  assert.equal(labels((k) => k !== "tickets").includes("Tickets"), false);
});
