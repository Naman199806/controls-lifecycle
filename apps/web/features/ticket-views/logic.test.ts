import assert from "node:assert/strict";
import { test } from "node:test";
import { changeFor, undoPlan } from "../tickets/bulk";
import { applyBulk, applyChange, buildTicket } from "../tickets/logic";
import type { Person, Ticket } from "../tickets/types";
import { applyView, keyAction, mentionsFor, moveCursor, NO_PRESET, readConfig, slaState, starterViews } from "./logic";

const me: Person = { id: "me", name: "You" };
const maria: Person = { id: "u-maria", name: "Maria Gomez" };
const AT = "2026-12-16T08:00:00.000Z";
let n = 0;
const nid = () => `id-${++n}`;
const make = (o: Partial<Parameters<typeof buildTicket>[0]> = {}, existing: Ticket[] = []) =>
  buildTicket({ title: "Capper torque fault", owner: maria, ...o }, existing, maria, AT, nid);
const hours = (h: number) => Date.parse(AT) + h * 3_600_000;

test("SLA state: on time, due soon in the last quarter (at most 24 h), late after due; closed has none", () => {
  const hold = make({ kind: "quality_hold" }); // 24 h span, so due soon in the last 6 h
  assert.equal(slaState(hold, hours(17)), "on_time");
  assert.equal(slaState(hold, hours(18)), "due_soon");
  assert.equal(slaState(hold, hours(24)), "due_soon");
  assert.equal(slaState(hold, hours(24.1)), "late");
  const idea = make({ kind: "improvement" }); // 336 h span: due soon only in the last 24 h
  assert.equal(slaState(idea, hours(311)), "on_time");
  assert.equal(slaState(idea, hours(312)), "due_soon");
  assert.equal(slaState(make({ due_on: "2026-12-18" }), hours(2)), "on_time");
  assert.equal(slaState(hold, hours(2), "2026-12-16T09:00:00Z"), "late", "a department request's own timer wins");
  assert.equal(slaState({ ...hold, status: "done" }, hours(99)), null);
});

test("views never show a restricted ticket to someone who may not open it", () => {
  const open = make({ title: "Open one", assignees: [me] });
  const secret = make({ title: "HR matter", restricted: true }, [open]);
  const ctx = { today: "2026-12-16", now: hours(100), viewer: { id: "me", admin: false } };
  for (const v of starterViews("maintenance", null)) {
    assert.ok(!applyView([open, secret], v.config.filters, v.config.preset, ctx).includes(secret), v.name);
  }
  assert.equal(applyView([open, secret], starterViews(null, null)[0].config.filters, NO_PRESET, { ...ctx, viewer: { id: "me", admin: true } }).length, 1);
});

test("starter views: My open, Due today, Breaching SLA, Waiting on me, This line", () => {
  assert.deepEqual(starterViews("quality", "l1").map((v) => v.name), ["My open", "Due today", "Breaching SLA", "Waiting on me", "This line"]);
  assert.equal(starterViews("npi", null).length, 4);
  const hold = make({ kind: "quality_hold", line_id: "l1", line_name: "L1" });
  const order = make({ assignees: [me], due_on: "2026-12-16" }, [hold]);
  const ctx = { today: "2026-12-16", now: hours(30), viewer: { id: "me", admin: false } };
  const run = (dept: string | null, id: string) => {
    const v = starterViews(dept, "l1").find((x) => x.id === `starter:${id}`)!;
    return applyView([hold, order], v.config.filters, v.config.preset, ctx).map((t) => t.id);
  };
  assert.deepEqual(run("quality", "breaching"), [hold.id]);
  assert.deepEqual(run("maintenance", "breaching"), [order.id]);
  assert.deepEqual(run("npi", "breaching"), [hold.id, order.id]);
  assert.deepEqual(run(null, "due-today"), [order.id]);
  assert.deepEqual(run(null, "waiting-on-me"), [order.id]);
  assert.deepEqual(run(null, "my-open"), [order.id]);
  assert.deepEqual(run(null, "this-line"), [hold.id]);
});

test("a stored view is sanitised", () => {
  const c = readConfig({ filters: { mine: true, status: "nope" }, preset: { sla: "bad", kinds: ["rework", "x"] }, sort: "zzz", columns: ["age", "?"] });
  assert.deepEqual([c.filters.mine, c.filters.status, c.preset.sla, c.preset.kinds, c.sort, c.columns], [true, "", "", ["rework"], "smart", ["age"]]);
});

test("keys: j k x a l e, never while typing or with a modifier", () => {
  assert.deepEqual(["j", "k", "x", "a", "l", "e", "q"].map((key) => keyAction({ key }, false)), ["down", "up", "select", "assign", "label", "close", null]);
  assert.equal(keyAction({ key: "e" }, true), null);
  assert.equal(keyAction({ key: "a", ctrlKey: true }, false), null);
  assert.deepEqual([moveCursor(0, -1, 3), moveCursor(2, 1, 3), moveCursor(0, 1, 0)], [0, 2, 0]);
});

test("one undo puts a whole batch back, and leaves a ticket someone changed since", () => {
  const a = make({ labels: ["pm"] });
  const b = make({}, [a]);
  for (const action of [
    { action: "assign", assignee: maria }, { action: "label", label: "Safety" }, { action: "due", due_on: "2026-12-20" },
    { action: "status", status: "done", close_reason: "wont_fix" },
  ] as const) {
    const before = [a, b];
    const after = before.map((t) => { const c = changeFor(action, t); return c ? applyChange(t, c, me, AT, nid()) : t; });
    let current = after;
    for (const u of undoPlan(action, before, after, after).changes) current = applyBulk(current, new Set([u.id]), u.change, me, AT, nid).tickets;
    current.forEach((t, i) => {
      assert.deepEqual([t.assignees, t.labels, t.due_on, t.status, t.close_reason], [before[i].assignees, before[i].labels, before[i].due_on, before[i].status, before[i].close_reason], action.action);
    });
  }
  const after = [a, b].map((t) => applyChange(t, { kind: "due", to: "2026-12-20" }, me, AT, nid()));
  const moved = applyChange(after[1], { kind: "due", to: "2026-12-31" }, maria, AT, nid());
  const plan = undoPlan({ action: "due", due_on: "2026-12-20" }, [a, b], after, [after[0], moved]);
  assert.deepEqual([plan.changes.map((c) => c.id), plan.skipped.map((s) => s.id)], [[a.id], [b.id]]);
});

test("a mention shows once per comment, not for my own words or a ticket I may not open", () => {
  const t = applyChange(make(), { kind: "comment", text: "@You and again @You, please look" }, maria, AT, "c1");
  const own = applyChange(t, { kind: "comment", text: "@You note to self" }, me, AT, "c2");
  const other = applyChange(own, { kind: "comment", text: "@Yourself is not me" }, maria, AT, "c3");
  assert.deepEqual(mentionsFor([other], { ...me, admin: false }).map((m) => m.id), ["c1"]);
  assert.deepEqual(mentionsFor([{ ...other, restricted: true }], { ...me, admin: false }), []);
});
