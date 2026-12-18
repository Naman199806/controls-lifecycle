import { test } from "node:test";
import assert from "node:assert/strict";
import { resolveActions } from "./resolve";
import { visibleActions, type ActionAccess } from "./registry";

const known = {
  lines: [{ id: "line-4", name: "Line 4" }],
  machines: [{ id: "m-cap", name: "Capper SC-400", lineId: "line-4" }],
};
const all: ActionAccess = { canOpen: () => true, allowed: () => true };
const ids = (hits: { action: { id: string } }[]) => hits.map((h) => h.action.id);

test("nothing typed on a machine page: the 'here' actions, assign only with a ticket", () => {
  const hits = resolveActions("", { lineId: "line-4", machineId: "m-cap" }, known, all);
  assert.ok(hits.length >= 5 && hits.every((h) => h.here));
  assert.ok(!ids(hits).includes("assign-me"));
  assert.ok(ids(resolveActions("", { ticketId: "t-1" }, known, all)).includes("assign-me"));
});

test("nothing typed with no page context: no actions", () => {
  assert.deepEqual(resolveActions("", {}, known, all), []);
});

test("here actions rank above others when typing", () => {
  const hits = resolveActions("ticket", { ticketId: "t-1" }, known, all);
  assert.equal(hits[0].action.id, "new-ticket");
  const r = resolveActions("a", { ticketId: "t-1" }, known, all);
  const firstNotHere = r.findIndex((h) => !h.here);
  assert.ok(firstNotHere === -1 || r.slice(firstNotHere).every((h) => !h.here));
});

test("typed arguments prefill the link", () => {
  const [h] = resolveActions("ticket L4 conveyor jam", {}, known, all);
  assert.equal(h.href, "/tickets/new?line=line-4&title=conveyor+jam");
  assert.match(h.label, /conveyor jam/);
});

test("the machine you are on fills the machine when nothing else is typed", () => {
  const [h] = resolveActions("downtime", { lineId: "line-4", machineId: "m-cap" }, known, all);
  assert.match(h.href, /^\/incidents\/new\?machine=m-cap&source=machine/);
  assert.equal(h.sublabel, "Capper SC-400 · Line 4");
});

test("a typed line replaces the machine from the page", () => {
  const [h] = resolveActions("ticket L4 slow", { lineId: "other", machineId: "m-x" }, known, all);
  assert.ok(!h.href.includes("m-x"));
  assert.ok(h.href.includes("line=line-4"));
});

test("hidden actions never show, typed or not", () => {
  const noTickets: ActionAccess = { canOpen: (k) => k !== "tickets", allowed: () => true };
  const noCreate: ActionAccess = { canOpen: () => true, allowed: (p) => p !== "tickets.create" };
  const ctx = { lineId: "line-4", machineId: "m-cap", ticketId: "t-1" };
  for (const a of [noTickets, noCreate]) {
    assert.ok(!visibleActions(ctx, a).some((d) => d.id === "new-ticket"));
    assert.deepEqual(resolveActions("ticket jam", ctx, known, a).filter((h) => h.action.id === "new-ticket"), []);
    assert.ok(!ids(resolveActions("", ctx, known, a)).includes("work-order"));
  }
  assert.ok(!ids(resolveActions("assign", {}, known, all)).includes("assign-me"));
});

test("fuzzy words reach an action by keyword", () => {
  assert.ok(ids(resolveActions("mute", { machineId: "m-cap" }, known, all)).includes("snooze-alert"));
});
