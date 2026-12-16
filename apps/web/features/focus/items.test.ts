import { test } from "node:test";
import assert from "node:assert/strict";
import { activeItem, isActive, navGroups, NAV_ITEMS } from "../../components/shell/nav-items";
import { appRoutes, sample } from "../../components/shell/route-list";
import {
  focusActive, focusItems, focusLine, focusNav, focusPhoneBar, lineMainHref, RESULTS_HREF, sidebarFor,
} from "./items";

const LINE = "line-a1";

test("the five, in order, with Line main on the pilot line", () => {
  const items = focusItems(LINE);
  assert.deepEqual(items.map((i) => i.label), ["Home", "Stops", "Line main", "Results", "Review"]);
  assert.deepEqual(items.map((i) => i.href), ["/", "/incidents", "/lines/line-a1/hub", RESULTS_HREF, "/review"]);
  assert.equal(items.find((i) => i.key === "review")?.badge, "review");
  for (const i of items) assert.ok(i.hint.length > 10, i.label);
  assert.equal(lineMainHref(null), "/lines");
  assert.equal(lineMainHref("a b"), "/lines/a%20b/hub");
});

test("setting on: five items and one More; off or unknown: the usual sidebar", () => {
  const on = sidebarFor(true, "engineer", { admin: true, lineId: LINE });
  assert.equal(on.mode, "focus");
  if (on.mode === "focus") {
    assert.equal(on.items.length, 5);
    assert.ok(on.more.length > 0);
  }
  for (const v of [false, null, undefined]) {
    const off = sidebarFor(v, "engineer", { admin: true, lineId: LINE });
    assert.equal(off.mode, "full");
    if (off.mode === "full") assert.deepEqual(off.groups, navGroups("engineer", { admin: true }));
  }
});

test("More holds every other item of the usual sidebar, nothing removed, nothing twice", () => {
  for (const persona of ["engineer", "manager", "maintenance", null] as const) {
    for (const admin of [true, false, null]) {
      const nav = focusNav(persona, { admin, lineId: LINE });
      const usual = navGroups(persona, { admin }).flatMap((g) => g.items);
      for (const u of usual) {
        const kept = nav.items.some((i) => i.href === u.href) || nav.more.some((m) => m.href === u.href);
        assert.ok(kept, `${persona}/${admin}: ${u.label} missing`);
      }
      const hrefs = [...nav.items, ...nav.more].map((i) => i.href);
      assert.equal(new Set(hrefs).size, hrefs.length, `${persona}: duplicate item`);
      assert.equal(nav.more.some((m) => ["/", "/incidents", "/review"].includes(m.href)), false);
    }
  }
  const eng = focusNav("engineer", { admin: true, lineId: LINE }).more.map((m) => m.label);
  assert.deepEqual(eng, ["Lines", "Alerts", "Line book", "Spares", "Find a part", "Sourcing", "Fixtures and brackets", "Connect data", "Settings"]);
});

test("nothing hidden is broken by URL: every route the usual sidebar reaches lights up one of the five or More", () => {
  const nav = focusNav("engineer", { admin: true, lineId: LINE });
  let inMore = 0;
  for (const r of appRoutes()) {
    const path = sample(r);
    if (!activeItem(path)) continue;                         // chrome-free pages stay chrome-free
    const hit = focusActive(nav, path);
    assert.ok(hit, `${r} has no place in the focus sidebar`);
    if (hit.kind === "more") inMore += 1;
  }
  assert.ok(inMore > 30, `only ${inMore} routes under More`);
  // focus never disables anything: items are plain links
  for (const i of [...nav.items, ...nav.more]) assert.equal("disabled" in i, false);
});

test("the five light up their own pages; the rest open More", () => {
  const nav = focusNav("engineer", { admin: true, lineId: LINE });
  const at = (p: string) => { const h = focusActive(nav, p); return h && (h.kind === "item" ? h.item.label : `More > ${h.item.label}`); };
  assert.equal(at("/"), "Home");
  assert.equal(at("/incidents/inc-1"), "Stops");
  assert.equal(at("/my-work"), "Stops");
  assert.equal(at("/lines/line-a1/hub/changes/cr-1"), "Line main");
  assert.equal(at("/settings/plan"), "Results");
  assert.equal(at("/review"), "Review");
  assert.equal(at("/workspace"), "Review");
  assert.equal(at("/lines/line-a1/pm"), "More > Lines");
  assert.equal(at("/lines/line-b2/hub"), "More > Lines");     // another line's main is not the pilot's
  assert.equal(at("/spares"), "More > Spares");
  assert.equal(at("/settings/focus"), "More > Settings");
  assert.equal(at("/login"), null);
});

test("persona: the line owner gets the five on their pilot line, Review with its badge, and Settings in More", () => {
  const nav = focusNav("engineer", { admin: true, lineId: focusLine(LINE, "line-a2") });
  assert.equal(nav.items[2].href, "/lines/line-a1/hub");     // the pilot line wins over the home line
  assert.equal(nav.items[4].badge, "review");
  assert.ok(nav.more.some((m) => m.label === "Settings"));
  assert.ok(isActive(nav.items[0], "/"));
  // the line owner's daily line pages (PM, SOPs, shift) are one click away under More > Lines
  assert.equal(focusActive(nav, "/lines/line-a1/shift")?.item.label, "Lines");
});

test("persona: the tech keeps My work (under Stops), Find a part and Spares (under More), no Settings", () => {
  const nav = focusNav("maintenance", { admin: false, lineId: focusLine(null, "line-a2") });
  assert.equal(nav.items[2].href, "/lines/line-a2/hub");     // no pilot line known: the tech's home line
  assert.equal(focusActive(nav, "/my-work")?.item.label, "Stops");
  assert.deepEqual(nav.more.map((m) => m.label), ["My work", "Line book", "Find a part", "Spares"]);
  assert.equal(nav.more.some((m) => m.label === "Settings"), false);
  assert.deepEqual(focusPhoneBar(LINE).map((p) => p.label), ["Home", "Stops", "Line main", "Search", "More"]);
  assert.equal(focusPhoneBar(LINE)[2].href, "/lines/line-a1/hub");
});

test("the usual sidebar is unchanged (focus only adds, never edits NAV_ITEMS)", () => {
  assert.ok(NAV_ITEMS.some((i) => i.label === "Lines"));
  assert.equal(NAV_ITEMS.some((i) => i.label === "Stops"), false);
});
