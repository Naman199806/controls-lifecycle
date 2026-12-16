import assert from "node:assert/strict";
import { test } from "node:test";
import { pageHiddenForRole } from "../../components/shell/nav-items";
import { appRoutes } from "../../components/shell/route-list";
import {
  activeKey, addGroup, compose, defaultKeys, forEveryone, MAX_GROUPS, MAX_LABEL, MAX_LOCKS, MAX_PINS, movePin, pinPage, removeGroup, renameGroup,
  renamePin, setGroup, sidebarModel, toggleLock, unpinPage, type Ctx, type Prefs,
} from "./logic";
import { PAGES, pageByKey } from "./pages";

const ctx = (over: Partial<Ctx> = {}): Ctx => ({ role: "maintenance", admin: false, roleDefault: null, locked: [], ...over });
const keys = (p: { pins: { key: string }[] }) => p.pins.map((x) => x.key);
const full = (n: number): Prefs => ({ pins: PAGES.filter((p) => !p.admin).slice(0, n).map((p) => ({ key: p.key })), groups: [] });

test("every catalog key is unique and every link opens a real page", () => {
  assert.equal(new Set(PAGES.map((p) => p.key)).size, PAGES.length);
  const routes = new Set(appRoutes());
  for (const p of PAGES) {
    assert.ok(routes.has(p.item.href), `${p.key}: ${p.item.href}`);
    if (p.item.lineHref !== undefined) assert.ok(routes.has(`/lines/[id]${p.item.lineHref}`), `${p.key}: ${p.item.lineHref}`);
  }
});

test("role defaults, in the brief's order; admins also get Settings", () => {
  const labels = (role: Parameters<typeof defaultKeys>[0]) => defaultKeys(role, false).map((k) => pageByKey(k)!.item.label);
  assert.deepEqual(labels("line-owner"), ["Home", "My line", "Tickets", "Projects", "Line book", "Weekly review"]);
  assert.deepEqual(labels("maintenance"), ["Home", "My work", "Tickets", "PM", "Machines", "Floor view"]);
  assert.deepEqual(labels("quality"), ["Home", "Tickets", "Operator rounds", "Line book", "Reports"]);
  assert.deepEqual(labels("controls"), ["Home", "Tickets", "Connect data", "Data health", "What changed"]);
  assert.deepEqual(labels("manager"), ["Home", "Plant overview", "Weekly review", "Projects", "Tickets"]);
  assert.deepEqual(labels(null), labels("line-owner"));
  assert.equal(defaultKeys("manager", true).at(-1), "settings");
  assert.equal(defaultKeys("manager", null).includes("settings"), false);
});

test("a plant admin's role default replaces the built-in one; Home stays first", () => {
  const view = compose(null, ctx({ roleDefault: ["tickets", "spares"] }));
  assert.deepEqual(keys(view), ["home", "tickets", "spares"]);
});

test("a plant default made from an admin's pins carries no admin pages; admins still get Settings", () => {
  const roleDefault = forEveryone(["home", "tickets", "settings", "admin"]);
  assert.deepEqual(roleDefault, ["home", "tickets"]);
  assert.equal(compose(null, ctx({ roleDefault })).hidden, 0);
  assert.deepEqual(keys(compose(null, ctx({ roleDefault, admin: true }))), ["home", "tickets", "settings"]);
});

test("at most 12 pins: the 13th is refused; an over-long saved list is trimmed, never silently dropped", () => {
  assert.equal(MAX_PINS, 12);
  const at12 = full(12);
  assert.equal(compose(at12, ctx()).pins.length, 12);
  const res = pinPage(at12, "voice", ctx());
  assert.equal(res.ok, false);
  assert.match(res.ok ? "" : res.why, /12/);
  const over = compose(full(14), ctx());
  assert.equal(over.pins.length, 12);
  assert.equal(over.overflow, 2);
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
  const crowded = compose(full(12), ctx({ locked: ["voice"] }));
  assert.equal(crowded.pins.length, 12);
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
  assert.deepEqual(keys(view), defaultKeys("quality", false));
});

test("the sidebar model: pins, then everything else the person can open under More tools", () => {
  const m = sidebarModel(compose(null, ctx()), ctx());
  assert.deepEqual(m.pins.map((i) => i.label), ["Home", "My work", "Tickets", "PM", "Machines", "Floor view"]);
  const more = m.more.map((i) => i.label);
  for (const l of ["Projects", "Spares", "Reports", "ROI"]) assert.ok(more.includes(l), l);
  for (const l of ["Tickets", "Settings", "Admin"]) assert.equal(more.includes(l), false, l);
  assert.ok(sidebarModel(compose(null, ctx({ admin: true })), ctx({ admin: true })).more.some((i) => i.label === "Admin"));
});

test("the current page lights exactly the most specific entry", () => {
  const items = PAGES.map((p) => p.item);
  const on = (path: string) => activeKey(path, items);
  assert.equal(on("/"), "home");
  assert.equal(on("/tickets/abc"), "tickets");
  assert.equal(on("/work-orders"), "tickets");
  assert.equal(on("/projects"), "projects");
  assert.equal(on("/lines"), "lines");
  assert.equal(on("/lines/line-a1"), "my-line");
  assert.equal(on("/lines/line-a1/pm"), "pm");
  assert.equal(on("/lines/line-a1/review"), "weekly-review");
  assert.equal(on("/floor"), "floor");
  assert.equal(on("/floor/rounds"), "rounds");
  assert.equal(on("/login"), null);
  // without a PM entry the line page belongs to what is shown
  assert.equal(activeKey("/lines/line-a1/pm", items.filter((i) => i.key === "lines")), "lines");
});

test("no role is told that one of its own default pins is usually somebody else's", () => {
  for (const role of ["line-owner", "manager", "maintenance", "quality", "controls"] as const) {
    for (const key of defaultKeys(role, false)) {
      const { item } = pageByKey(key)!;
      assert.equal(pageHiddenForRole(item.href, role, false), false, `${role}: ${key} ${item.href}`);
    }
  }
});
