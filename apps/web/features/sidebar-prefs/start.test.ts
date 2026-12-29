/** Brief 375: each role starts with at most seven entries, chosen by the task; everything else is under All pages. */
import assert from "node:assert/strict";
import { test } from "node:test";
import { accessFor, viewerFor } from "../access/logic";
import { compose, type CanOpen, type Ctx } from "./logic";
import { PAGES } from "./pages";
import { buildSections } from "./sections";
import { MAX_ENTRIES, restSection, startItems, type Starter } from "./start";

const all: CanOpen = () => true;
const who = (over: Partial<Starter> = {}): Starter => ({ role: "line-owner", department: null, operator: false, ...over });
const labels = (w: Partial<Starter>, pinned = ["home"], can = all) => startItems(who(w), can, pinned).map((i) => i.label);

/** The brief's five roles and their three commonest tasks, as the menu entries that start them. */
const ROLES: [string, Partial<Starter>, string, string[]][] = [
  ["operator", { role: "maintenance", operator: true }, "maintenance", ["Operator rounds", "Incidents", "Capture a fix"]],
  ["maintenance", { role: "maintenance" }, "maintenance", ["My work", "Incidents", "Spares"]],
  ["line owner", { role: "line-owner" }, "production", ["My lines", "Weekly review", "Tickets"]],
  ["plant manager", { role: "manager" }, "plant_leadership", ["Plant", "Weekly review", "Reports"]],
  ["IT", { role: "controls" }, "controls", ["Connect data", "Settings", "Data health"]],
];

for (const [name, w, department, tasks] of ROLES) {
  test(`${name}: Home, the start entries and All pages are at most seven, and hold the three tasks`, () => {
    const viewer = viewerFor({ department, level: "individual" });
    // IT runs the company's settings: they are an owner or admin.
    const got = labels(w, ["home"], (k) => (name === "IT" && k === "settings") || accessFor(k, viewer) !== "none");
    assert.ok(1 + got.length + 1 <= MAX_ENTRIES, got.join(", "));
    for (const t of tasks) assert.ok(got.includes(t), `${name}: ${t} not in ${got.join(", ")}`);
  });
}

test("every department has a start list", () => {
  for (const department of ["plant_leadership", "production", "maintenance", "quality", "controls", "process_engineering", "continuous_improvement", "npi"]) {
    assert.equal(labels({ department }).length, MAX_ENTRIES - 2, department);
  }
});

test("a page the person cannot open is skipped, and the next task takes its place", () => {
  const got = labels({ role: "controls" }, ["home"], (k) => k !== "settings");
  assert.equal(got.includes("Settings"), false);
  assert.equal(got.length, MAX_ENTRIES - 2);
});

test("what a person pinned or reordered stays; the start entries only fill what is left", () => {
  const ctx: Ctx = { role: "maintenance", admin: false, roleDefault: null, locked: [] };
  const saved = { pins: ["home", "reports", "spares", "floor"].map((key) => ({ key, ...(key === "spares" ? { label: "Shelf" } : {}) })), groups: [] };
  const view = compose(saved, ctx);
  const got = labels({ role: "maintenance" }, view.pins.map((p) => p.key));
  assert.deepEqual(view.pins.map((p) => p.label), ["Home", "Reports", "Shelf", "Floor view"]);
  assert.deepEqual(got, ["My work", "Work orders"]);
  assert.equal(view.pins.length + got.length + 1, MAX_ENTRIES);
  assert.deepEqual(labels({}, ["home", "a", "b", "c", "d", "e", "f", "g"]), [], "a full menu of pins gets nothing added");
});

test("All pages: the sections plus the rest hold every page the person can open, each address once", () => {
  const sections = buildSections({ role: "line-owner", department: null, level: null }, { can: all, admin: true });
  const rest = restSection(sections, all);
  assert.equal(rest.key, "rest");
  const address = (i: { href: string; lineHref?: string; dynamic?: string }) => `${i.href}|${i.lineHref ?? ""}|${i.dynamic ?? ""}`;
  const shown = new Set([...sections.flatMap((s) => s.items), ...rest.items].map(address));
  for (const p of PAGES) if (p.key !== "home") assert.ok(shown.has(address(p.item)), p.key);
  assert.equal(new Set(rest.items.map(address)).size, rest.items.length, "no address twice");
  assert.equal(restSection(sections, (k) => k !== "cad").items.some((i) => i.key === "cad"), false);
});
