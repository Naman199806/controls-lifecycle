import { test } from "node:test";
import assert from "node:assert/strict";
import { defaultOpen, isSectionOpen, NAV_SECTIONS, parseStoredSections, sectionBadge, SECTIONS_KEY } from "./nav-items";

const section = (key: string) => NAV_SECTIONS.find((s) => s.key === key)!;

test("first visit: Maintenance open for everyone; line owner adds Plant + Improve, admins add Data & setup", () => {
  assert.deepEqual(defaultOpen("engineer"), ["plant", "maintenance", "improve"]);
  assert.deepEqual(defaultOpen(null), ["plant", "maintenance", "improve"]);
  assert.deepEqual(defaultOpen("manager"), ["improve"]);   // brief 183: the manager has no Fix section
  assert.deepEqual(defaultOpen("maintenance", false), ["maintenance"]);
  assert.deepEqual(defaultOpen("manager", true), ["improve", "data"]);
  assert.deepEqual(defaultOpen("engineer", null), ["plant", "maintenance", "improve"], "unknown role: no admin default");
  for (const p of ["engineer", "maintenance", null] as const) assert.ok(defaultOpen(p).includes("maintenance"), `${p}: Work orders one click away`);
});

test("the current section is always open; others follow what was remembered, else the default", () => {
  const base = { current: "parts" as const, stored: { plant: false, data: true }, defaults: defaultOpen("engineer") };
  assert.equal(isSectionOpen("parts", { ...base, stored: { parts: false } }), true, "current wins over a remembered shut");
  assert.equal(isSectionOpen("plant", base), false, "remembered shut beats the default");
  assert.equal(isSectionOpen("data", base), true, "remembered open");
  assert.equal(isSectionOpen("improve", base), true, "default");
  assert.equal(isSectionOpen("more", base), false, "More tools is shut until opened");
  assert.equal(isSectionOpen("parts", { ...base, foldedHere: "parts" }), false, "folded by hand on this page");
});

test("phone More: the same sections, folded (only the current one open)", () => {
  const s = { current: "maintenance" as const, stored: { plant: true }, defaults: defaultOpen("engineer"), folded: true };
  assert.deepEqual(NAV_SECTIONS.filter((x) => isSectionOpen(x.key, s)).map((x) => x.key), ["maintenance"]);
});

test("remembered state: key rl.nav.sections, junk ignored", () => {
  assert.equal(SECTIONS_KEY, "rl.nav.sections");
  assert.deepEqual(parseStoredSections('{"plant":false,"more":true,"admin":true,"bogus":true,"parts":"yes"}'), { plant: false, more: true });
  assert.equal(parseStoredSections("not json"), null);
  assert.equal(parseStoredSections("[1]"), null);
  assert.equal(parseStoredSections(null), null);
});

test("a shut section rolls its badges up into one count on the header", () => {
  assert.equal(sectionBadge(section("improve"), { review: { count: 4 }, alerts: 3 }), "7");
  assert.equal(sectionBadge(section("improve"), { review: { count: 50, more: true }, alerts: null }), "50+");
  assert.equal(sectionBadge(section("improve"), { review: { count: null }, alerts: 0 }), null);
  assert.equal(sectionBadge(section("parts"), { review: { count: 4 }, alerts: 3 }), null, "no badges in Parts");
});
