import { test } from "node:test";
import assert from "node:assert/strict";
import { isSectionOpen, NAV_SECTIONS, parseStoredSections, sectionBadge, SECTIONS_KEY } from "./nav-items";

const section = (key: string) => NAV_SECTIONS.find((s) => s.key === key)!;

test("brief 231: a section is open unless shut by hand; the page's own section stays open unless folded on it", () => {
  const base = { current: null, stored: null };
  assert.equal(isSectionOpen("work", base), true, "first visit: open");
  assert.equal(isSectionOpen("work", { ...base, stored: { work: false } }), false, "remembered");
  assert.equal(isSectionOpen("work", { ...base, stored: { work: false }, current: "work" }), true, "the page is in it");
  assert.equal(isSectionOpen("work", { ...base, current: "work", foldedHere: "work" }), false);
});

test("remembered state: key rl.nav.sections, junk ignored", () => {
  assert.equal(SECTIONS_KEY, "rl.nav.sections");
  assert.deepEqual(parseStoredSections('{"me":false,"work":true,"all":true,"bogus":true}'), { me: false, work: true, all: true });
  assert.equal(parseStoredSections("not json"), null);
  assert.equal(parseStoredSections("[1]"), null);
  assert.equal(parseStoredSections(null), null);
});

test("a shut section rolls its badges up into one count on the header", () => {
  assert.equal(sectionBadge(section("improve"), { review: { count: 4 }, alerts: 3 }), "10", "review, my alerts and alerts");
  assert.equal(sectionBadge(section("improve"), { review: { count: 50, more: true }, alerts: null }), "50+");
  assert.equal(sectionBadge(section("improve"), { review: { count: null }, alerts: 0 }), null);
  assert.equal(sectionBadge(section("parts"), { review: { count: 4 }, alerts: 3 }), null, "no badges in Parts");
});

test("brief 375: All pages starts shut, opens by hand or when the page is only in there", () => {
  const base = { current: null, stored: null };
  assert.equal(isSectionOpen("all", base), false);
  assert.equal(isSectionOpen("all", { ...base, stored: { all: true } }), true);
  assert.equal(isSectionOpen("all", { ...base, inAll: true }), true);
  assert.equal(isSectionOpen("all", { ...base, inAll: true, foldedHere: "all" }), false);
});
