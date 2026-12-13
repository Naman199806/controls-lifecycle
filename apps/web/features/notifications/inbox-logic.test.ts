import assert from "node:assert/strict";
import { test } from "node:test";
import {
  buildDigest, DONE_DAYS, groupByDay, inQuietHours, markDone, openItems, pruneDone, roleView, visibleItems,
  type DoneMap, type InboxItem,
} from "./inbox-logic";

const NOW = new Date("2026-12-12T15:00:00");
const iso = (h: number) => new Date(NOW.getTime() - h * 3_600_000).toISOString();

const it = (id: string, over: Partial<InboxItem> = {}): InboxItem => ({
  id, type: "alert", topic: "part", text: `Item ${id}`, lineId: "line-a1", lineName: "Filler line 1", machine: null,
  at: iso(1), action: { label: "Open machine", href: "/machines/m1" }, ...over,
});

const ITEMS: InboxItem[] = [
  it("a", { topic: "stop", at: iso(1) }),
  it("b", { topic: "fault", lineId: "line-a2", lineName: "Packaging line 2", at: iso(2) }),
  it("c", { type: "review", topic: "part", lineId: null, lineName: null, at: iso(30) }),
  it("d", { type: "change", topic: "change", at: iso(40) }),
  it("e", { type: "notification", topic: "summary", lineId: "line-a2", lineName: "Packaging line 2", at: iso(50) }),
];

test("open items hide the ones marked done and count the rest", () => {
  const done = markDone({}, ["a", "b"], NOW, ITEMS);
  assert.deepEqual(openItems(ITEMS, done).map((i) => i.id), ["c", "d", "e"]);
});

test("Today holds items from this calendar day, Earlier the rest, newest first", () => {
  const g = groupByDay([ITEMS[1], ITEMS[0], ITEMS[2]], NOW);
  assert.deepEqual(g.today.map((i) => i.id), ["a", "b"]);
  assert.deepEqual(g.earlier.map((i) => i.id), ["c"]);
});

test("each role opens on its own view; everything is one choice away", () => {
  assert.deepEqual(roleView("manager", "line-a1").topics, ["summary", "change"]);
  assert.deepEqual(roleView("maintenance", "line-a1").topics, ["stop", "fault", "part", "work"]);
  assert.equal(roleView("line-owner", "line-a1").lineId, "line-a1");
  assert.equal(roleView("line-owner", null).lineId, null);
  assert.deepEqual(roleView(null, "line-a1"), { topics: null, lineId: null });
});

test("line owner sees their line and the plant-wide items; maintenance sees stops, faults, parts", () => {
  const owner = visibleItems(ITEMS, roleView("line-owner", "line-a1"), {});
  assert.deepEqual(owner.map((i) => i.id), ["a", "c", "d"]);
  const maint = visibleItems(ITEMS, roleView("maintenance", null), {});
  assert.deepEqual(maint.map((i) => i.id), ["a", "b", "c"]);
  const mgr = visibleItems(ITEMS, roleView("manager", null), {});
  assert.deepEqual(mgr.map((i) => i.id), ["d", "e"]);
});

test("filtering by line keeps that line only; by type keeps that type", () => {
  const view = { topics: null, lineId: null };
  assert.deepEqual(visibleItems(ITEMS, view, { line: "line-a2" }).map((i) => i.id), ["b", "e"]);
  assert.deepEqual(visibleItems(ITEMS, view, { type: "review" }).map((i) => i.id), ["c"]);
  assert.equal(visibleItems(ITEMS, view, { line: "all", type: "all" }).length, 5);
});

test("done items are kept 30 days, then dropped", () => {
  const old = new Date(NOW.getTime() - (DONE_DAYS + 1) * 86_400_000).toISOString();
  const recent = new Date(NOW.getTime() - 5 * 86_400_000).toISOString();
  const map: DoneMap = { x: { item: it("x"), doneAt: old }, y: { item: it("y"), doneAt: recent } };
  assert.deepEqual(Object.keys(pruneDone(map, NOW)), ["y"]);
});

test("marking done keeps a copy of the item so it stays findable", () => {
  const map = markDone({}, ["a"], NOW, ITEMS);
  assert.equal(map.a.item.text, "Item a");
  assert.equal(map.a.doneAt, NOW.toISOString());
});

test("quiet hours work across midnight and inside one day", () => {
  const q = { start: "22:00", end: "06:00" };
  assert.equal(inQuietHours(new Date("2026-12-12T23:30:00"), q), true);
  assert.equal(inQuietHours(new Date("2026-12-12T05:59:00"), q), true);
  assert.equal(inQuietHours(new Date("2026-12-12T06:00:00"), q), false);
  assert.equal(inQuietHours(new Date("2026-12-12T12:00:00"), q), false);
  assert.equal(inQuietHours(new Date("2026-12-12T13:00:00"), { start: "12:00", end: "14:00" }), true);
  assert.equal(inQuietHours(NOW, null), false);
});

test("the digest says what an email would say, groups by line, and sends nothing", () => {
  const d = buildDigest(ITEMS, NOW);
  assert.match(d.subject, /5 things need attention/);
  assert.equal(d.sections[0].heading, "Filler line 1");
  assert.ok(d.sections.some((s) => s.heading === "Packaging line 2"));
  assert.ok(d.sections.some((s) => s.heading === "Whole plant"));
  assert.match(d.footer, /Nothing is sent/);
  assert.equal(buildDigest([], NOW).subject, "Nothing needs attention");
});
