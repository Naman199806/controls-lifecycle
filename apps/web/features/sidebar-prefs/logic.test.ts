import assert from "node:assert/strict";
import { test } from "node:test";
import { PAGE_FALLBACKS } from "../../components/shell/fallbacks";
import { pageHiddenForRole } from "../../components/shell/nav-items";
import { appRoutes } from "../../components/shell/route-list";
import {
  activeKey, addGroup, compose, defaultKeys, forEveryone, MAX_GROUPS, MAX_LABEL, MAX_LOCKS, MAX_PINS, movePin, pinPage, removeGroup, renameGroup,
  renamePin, setGroup, toggleLock, unpinPage, type Ctx, type Prefs,
} from "./logic";
import { PAGES, pageByKey } from "./pages";

const ctx = (over: Partial<Ctx> = {}): Ctx => ({ role: "maintenance", admin: false, roleDefault: null, locked: [], ...over });
const keys = (p: { pins: { key: string }[] }) => p.pins.map((x) => x.key);
const full = (n: number): Prefs => ({ pins: PAGES.filter((p) => !p.admin).slice(0, n).map((p) => ({ key: p.key })), groups: [] });

test("every catalog key is unique and every link opens a real page", () => {
  assert.equal(new Set(PAGES.map((p) => p.key)).size, PAGES.length);
  const routes = new Set(appRoutes());
  for (const p of PAGES) {
    assert.ok(routes.has(p.item.href) || PAGE_FALLBACKS.some((f) => f.source === p.item.href), `${p.key}: ${p.item.href}`);
    if (p.item.lineHref !== undefined) assert.ok(routes.has(`/lines/[id]${p.item.lineHref}`), `${p.key}: ${p.item.lineHref}`);
  }
});

test("a plant admin's role default replaces the built-in one; Home stays first", () => {
  const view = compose(null, ctx({ roleDefault: ["tickets", "spares"] }));
  assert.deepEqual(keys(view), ["home", "tickets", "spares"]);
});

test("a plant default made from an admin's pins carries no admin pages (admins have Settings under Setup)", () => {
  const roleDefault = forEveryone(["home", "tickets", "settings", "admin"]);
  assert.deepEqual(roleDefault, ["home", "tickets"]);
  assert.equal(compose(null, ctx({ roleDefault })).hidden, 0);
  assert.deepEqual(keys(compose(null, ctx({ roleDefault, admin: true }))), ["home", "tickets"]);
});

test("at most 8 pins: the 9th is refused; an over-long saved list is trimmed, never silently dropped", () => {
  assert.equal(MAX_PINS, 8);
  const at8 = full(8);
  assert.equal(compose(at8, ctx()).pins.length, 8);
  const res = pinPage(at8, "voice", ctx());
  assert.equal(res.ok, false);
  assert.match(res.ok ? "" : res.why, /8/);
  const over = compose(full(12), ctx());
  assert.equal(over.pins.length, 8);
  assert.equal(over.overflow, 4);
});

test("locks: at most 3, always shown, can't be unpinned, survive the 12 limit", () => {
  assert.equal(MAX_LOCKS, 3);
  let locked: string[] = [];
  for (const k of ["tickets", "reports", "book"]) locked = toggleLock(locked, k);
  assert.deepEqual(toggleLock(locked, "spares"), locked, "a fourth lock is ignored");
  assert.deepEqual(toggleLock(locked, "book"), ["tickets", "reports"]);
  const view = compose({ pins: [{ key: "home" }, { key: "spares" }], groups: [] }, ctx({ locked }));
  assert.deepEqual(keys(view), ["home", "spares", "tickets", "reports", "book"]);
  assert.ok(view.pins.find((p) => p.key === "tickets")!.locked);
  assert.equal(unpinPage({ pins: view.saved.pins, groups: [] }, "tickets", ctx({ locked })).pins.some((p) => p.key === "tickets"), true);
  const crowded = compose(full(8), ctx({ locked: ["voice"] }));
  assert.equal(crowded.pins.length, 8);
  assert.ok(keys(crowded).includes("voice"));
  assert.equal(keys(crowded)[0], "home");
});

test("access: a page the person can't open hides with a count, can't be pinned, and comes back with the role", () => {
  const saved: Prefs = { pins: [{ key: "home" }, { key: "settings" }, { key: "tickets" }], groups: [] };
  const out = compose(saved, ctx({ admin: false }));
  assert.deepEqual(keys(out), ["home", "tickets"]);
  assert.equal(out.hidden, 1);
  assert.deepEqual(keys(out.saved), ["home", "settings", "tickets"], "kept, not lost");
  assert.deepEqual(keys(compose(saved, ctx({ admin: true }))), ["home", "settings", "tickets"]);
  assert.equal(pinPage(saved, "admin", ctx({ admin: false })).ok, false);
  assert.equal(compose(null, ctx({ admin: false, locked: ["settings"] })).pins.some((p) => p.key === "settings"), false);
  assert.equal(compose(saved, ctx({ admin: null })).hidden, 0, "unknown role keeps it");
});

test("unknown keys are ignored and Home cannot be unpinned or moved", () => {
  const view = compose({ pins: [{ key: "tickets" }, { key: "gone" }, { key: "home" }], groups: [] }, ctx());
  assert.deepEqual(keys(view), ["home", "tickets"]);
  assert.deepEqual(keys(unpinPage(view.saved, "home", ctx())), ["home", "tickets"]);
  assert.deepEqual(keys(movePin(view.saved, "home", "tickets")), ["home", "tickets"]);
  assert.deepEqual(keys(movePin(view.saved, "tickets", "home")), ["home", "tickets"]);
});

test("reorder: an item takes the target's place", () => {
  const p: Prefs = { pins: [{ key: "home" }, { key: "tickets" }, { key: "pm" }, { key: "floor" }], groups: [] };
  assert.deepEqual(keys(movePin(p, "floor", "tickets")), ["home", "floor", "tickets", "pm"]);
  assert.deepEqual(keys(movePin(p, "tickets", "pm")), ["home", "pm", "tickets", "floor"]);
});

test("rename: trimmed, at most 24 characters; empty or the original clears it", () => {
  const p: Prefs = { pins: [{ key: "home" }, { key: "tickets" }], groups: [] };
  assert.equal(MAX_LABEL, 24);
  assert.equal(renamePin(p, "tickets", "  My queue  ").pins[1].label, "My queue");
  assert.equal(renamePin(p, "tickets", "x".repeat(40)).pins[1].label!.length, 24);
  assert.equal(renamePin(p, "tickets", "Tickets").pins[1].label, undefined);
  assert.equal(renamePin(p, "tickets", "   ").pins[1].label, undefined);
  const view = compose(renamePin(p, "tickets", "My queue"), ctx());
  assert.deepEqual([view.pins[1].label, view.pins[1].original], ["My queue", "Tickets"]);
});

test("headings: at most 6, ungrouped first then each heading; removing one keeps its pins", () => {
  let p: Prefs = { pins: [{ key: "home" }, { key: "tickets" }, { key: "pm" }], groups: [] };
  p = addGroup(p, "Daily");
  p = setGroup(p, "tickets", "Daily");
  assert.deepEqual(keys(p), ["home", "pm", "tickets"]);
  assert.equal(setGroup(p, "home", "Daily").pins[0].group, undefined);
  assert.equal(addGroup(p, "daily").groups.length, 1);
  for (let i = 0; i < 9; i++) p = addGroup(p, `G${i}`);
  assert.equal(p.groups.length, MAX_GROUPS);
  assert.equal(renameGroup(p, "Daily", "Shift").pins.at(-1)!.group, "Shift");
  const gone = removeGroup(p, "Daily");
  assert.equal(gone.pins.find((x) => x.key === "tickets")!.group, undefined);
});

test("reset: no saved prefs gives the role's default again", () => {
  const view = compose(null, ctx({ role: "quality" }));
  assert.deepEqual(keys(view), defaultKeys("quality"));
});

test("the current page lights exactly the most specific entry", () => {
  const items = PAGES.map((p) => p.item);
  const on = (path: string) => activeKey(path, items);
  assert.equal(on("/"), "home");
  assert.equal(on("/tickets/abc"), "tickets");
  assert.equal(on("/work-orders"), "work-orders");
  assert.equal(on("/projects"), "projects");
  assert.equal(on("/lines"), "plant");
  assert.equal(on("/lines/line-a1"), "my-lines");
  assert.equal(on("/lines/line-a1/pm"), "pm");
  assert.equal(on("/lines/line-a1/review"), "weekly-review");
  assert.equal(on("/floor"), "floor");
  assert.equal(on("/floor/rounds"), "rounds");
  assert.equal(on("/login"), null);
  // without a PM entry the line page belongs to what is shown
  assert.equal(activeKey("/lines/line-a1/pm", items.filter((i) => i.key === "plant")), "plant");
});

test("no role is told that one of its own default pins is usually somebody else's", () => {
  for (const role of ["line-owner", "manager", "maintenance", "quality", "controls"] as const) {
    for (const key of defaultKeys(role).filter((k) => !["company", "incidents", "roi", "floor", "capture", "select", "walkdown", "what-changed", "installed-base"].includes(k))) {
      const { item } = pageByKey(key)!;
      assert.equal(pageHiddenForRole(item.href, role, false), false, `${role}: ${key} ${item.href}`);
    }
  }
});
