import { test } from "node:test";
import assert from "node:assert/strict";
import { isSectionOpen, NAV_SECTIONS, parseStoredSections, sectionBadge, SECTIONS_KEY } from "./nav-items";

const section = (key: string) => NAV_SECTIONS.find((s) => s.key === key)!;

test("brief 221: More tools is shut until opened, stays open on its own pages unless folded by hand", () => {
  const base = { current: null, stored: null };
  assert.equal(isSectionOpen("more", base), false, "first visit: shut");
  assert.equal(isSectionOpen("more", { ...base, stored: { more: true } }), true, "remembered");
  assert.equal(isSectionOpen("more", { ...base, current: "more" }), true, "the page is in it");
  assert.equal(isSectionOpen("more", { ...base, current: "more", foldedHere: "more" }), false);
  assert.equal(isSectionOpen("more", { ...base, stored: { more: true }, folded: true }), false, "phone: folded");
});

test("remembered state: key rl.nav.sections, junk ignored", () => {
  assert.equal(SECTIONS_KEY, "rl.nav.sections");
  assert.deepEqual(parseStoredSections('{"plant":false,"more":true,"admin":true,"bogus":true}'), { more: true });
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
