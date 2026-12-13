import { test } from "node:test";
import assert from "node:assert/strict";
import { SECTION_ITEMS, NAV_SECTIONS } from "../../components/shell/nav-items";
import { GLOSSARY_KEYS } from "../../lib/glossary";
import { HELP_PAGES, helpFor, helpSearchItems, supportMailto } from "./pages";

test("every page in the module map has at least a purpose line", () => {
  const moreHrefs = NAV_SECTIONS.flatMap((s) => s.items).map((i) => i.href);
  for (const href of new Set([...SECTION_ITEMS.map((i) => i.href), ...moreHrefs, "/lines/line-a1", "/machines/m1", "/hmi", "/voice", "/use-cases", "/roi", "/cad", "/migrate"])) {
    const h = helpFor(href);
    assert.ok(h && h.purpose.length > 10, `${href}: no purpose line`);
  }
});

test("the 20 main pages carry three steps and only known glossary terms", () => {
  const full = HELP_PAGES.filter((p) => p.steps);
  assert.equal(full.length, 20);
  for (const p of full) {
    assert.equal(p.steps!.length, 3, p.route);
    assert.ok(p.purpose.split(/[.!?]\s/).length <= 2 && p.purpose.length < 140, `${p.route}: one sentence`);
    for (const t of p.terms ?? []) assert.ok(GLOSSARY_KEYS.includes(t), `${p.route}: unknown term ${t}`);
  }
});

test("other pages show the purpose only; unknown pages get nothing", () => {
  const h = helpFor("/cad")!;
  assert.equal(h.steps, undefined);
  assert.equal(helpFor("/login"), null);
});

test("help search items open the page with the panel", () => {
  const items = helpSearchItems();
  assert.ok(items.every((i) => i.kind === "help" && i.href.includes("help=1")));
  assert.ok(items.some((i) => i.label.startsWith("Help: ") && i.keywords?.includes("stuck")));
});

test("support link is a mailto, never a form", () => {
  assert.match(supportMailto("Work orders", "/work-orders"), /^mailto:[^?]+\?subject=/);
});
