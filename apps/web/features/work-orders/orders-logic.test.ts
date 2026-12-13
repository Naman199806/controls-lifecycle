import { test } from "node:test";
import assert from "node:assert/strict";
import {
  addView, applyBulk, applyChange, applyFilters, byStatus, createHref, facetCounts, isOverdue, myWork, nextNumber, ordersForSource,
  ordersToCsv, overdueCount, prefillFromQuery, readFilters, readViews, sortOrders,
} from "./orders-logic";
import { NO_FILTERS, UNASSIGNED, type Order } from "./orders-types";

const ME = { id: "me", name: "You" };
const MARIA = { id: "u-maria", name: "Maria Gomez" };
const TODAY = "2026-12-12";

function order(p: Partial<Order>): Order {
  return {
    id: "o", number: "RL-0001", title: "T", machine_id: "m1", machine_name: "Cap press", line_id: "l1", line_name: "Line 1",
    status: "open", priority: "normal", assignee: null, due_on: null, created_at: "2026-12-01T08:00:00Z", created_by: ME,
    updated_at: "2026-12-01T08:00:00Z", source: { kind: "manual", id: null, label: "Created here", href: null },
    fault_code: null, stop_minutes: null, cause: null, cause_source: null, activity: [], ...p,
  };
}

test("overdue means not done and due before today", () => {
  assert.equal(isOverdue(order({ due_on: "2026-12-11" }), TODAY), true);
  assert.equal(isOverdue(order({ due_on: TODAY }), TODAY), false);
  assert.equal(isOverdue(order({ due_on: "2026-12-01", status: "done" }), TODAY), false);
  assert.equal(isOverdue(order({ due_on: null }), TODAY), false);
});

test("filters combine and the counts are what picking the option would give", () => {
  const all = [
    order({ id: "1", line_id: "l1", status: "open", due_on: "2026-12-01" }),
    order({ id: "2", line_id: "l1", status: "assigned", assignee: MARIA }),
    order({ id: "3", line_id: "l2", status: "open", due_on: "2026-12-02" }),
  ];
  const f = { ...NO_FILTERS, line: "l1" };
  assert.deepEqual(applyFilters(all, f, TODAY).map((o) => o.id), ["1", "2"]);
  assert.deepEqual(applyFilters(all, { ...f, overdue: true }, TODAY).map((o) => o.id), ["1"]);
  // the status counts honour the line filter; the line counts ignore it
  assert.equal(facetCounts(all, f, "status", TODAY).get("open"), 1);
  assert.equal(facetCounts(all, f, "line", TODAY).get("l2"), 1);
  assert.equal(facetCounts(all, { ...NO_FILTERS, assignee: UNASSIGNED }, "status", TODAY).get("assigned"), undefined);
  assert.equal(overdueCount(all, f, TODAY), 1);
});

test("assigning an open order makes it Assigned and records who and when", () => {
  const next = applyChange(order({}), { kind: "assign", to: MARIA }, ME, "2026-12-12T09:00:00Z", "a1");
  assert.equal(next.status, "assigned");
  assert.equal(next.assignee?.name, "Maria Gomez");
  assert.equal(next.activity.length, 1);
  assert.deepEqual([next.activity[0].by.name, next.activity[0].at], ["You", "2026-12-12T09:00:00Z"]);
  assert.match(next.activity[0].text, /Assigned to Maria Gomez/);
  const back = applyChange(next, { kind: "assign", to: null }, ME, "2026-12-12T10:00:00Z", "a2");
  assert.equal(back.status, "open");
});

test("status, due date and notes are history entries; an empty note is ignored", () => {
  let o = order({});
  o = applyChange(o, { kind: "status", to: "in_progress" }, MARIA, "t1", "a1");
  o = applyChange(o, { kind: "due", to: "2026-12-20" }, MARIA, "t2", "a2");
  o = applyChange(o, { kind: "note", text: " Waiting on the encoder " }, MARIA, "t3", "a3");
  assert.deepEqual(o.activity.map((a) => a.text), ["Status: Open → In progress", "Due date set to 2026-12-20", "Note"]);
  assert.equal(o.activity[2].note, "Waiting on the encoder");
  assert.equal(applyChange(o, { kind: "note", text: "  " }, MARIA, "t4", "a4"), o);
});

test("bulk assign changes only the selected orders and skips ones that would not change", () => {
  const all = [order({ id: "1" }), order({ id: "2" }), order({ id: "3", assignee: MARIA, status: "assigned" })];
  let n = 0;
  const out = applyBulk(all, new Set(["1", "3"]), { kind: "assign", to: MARIA }, ME, "t", () => `a${++n}`);
  assert.equal(out[0].assignee?.id, "u-maria");
  assert.equal(out[1].assignee, null);
  assert.equal(out[2], all[2]);
  assert.equal(n, 1);
});

test("board groups by status in the five columns", () => {
  const cols = byStatus([order({ id: "1", status: "done" }), order({ id: "2", status: "waiting_parts" })], TODAY);
  assert.deepEqual(Object.keys(cols), ["open", "assigned", "in_progress", "waiting_parts", "done"]);
  assert.equal(cols.waiting_parts.length, 1);
});

test("sort: overdue first, then due date, done last", () => {
  const ids = sortOrders([
    order({ id: "done", status: "done", due_on: "2026-12-01" }), order({ id: "later", due_on: "2026-12-30" }),
    order({ id: "late", due_on: "2026-12-05" }), order({ id: "nodue" }),
  ], TODAY).map((o) => o.id);
  assert.deepEqual(ids, ["late", "later", "nodue", "done"]);
});

test("my work: only mine and not done, overdue then due today first", () => {
  const rows = myWork([
    order({ id: "a", assignee: ME, due_on: "2026-12-20", status: "assigned" }),
    order({ id: "b", assignee: ME, due_on: TODAY, status: "assigned" }),
    order({ id: "c", assignee: ME, due_on: "2026-12-01", status: "in_progress" }),
    order({ id: "d", assignee: MARIA, due_on: TODAY }),
    order({ id: "e", assignee: ME, status: "done" }),
  ], "me", TODAY);
  assert.deepEqual(rows.map((r) => [r.order.id, r.when]), [["c", "overdue"], ["b", "today"], ["a", "later"]]);
});

test("prefill carries machine, fault, stop minutes and a cited cause; it never invents a cause", () => {
  const q = new URLSearchParams(createHref({ from: "stop", machine: "mach-press", stop: "inc-1", fault: "E-101", minutes: 45,
    cause: "Worn encoder cable", causeSource: "Stop inc-1, fix note", back: "/incidents/inc-1" }).split("?")[1]);
  const p = prefillFromQuery(q, (id) => (id === "mach-press" ? "Cap press" : null));
  assert.equal(p.machine_id, "mach-press");
  assert.equal(p.fault_code, "E-101");
  assert.equal(p.stop_minutes, 45);
  assert.equal(p.cause, "Worn encoder cable");
  assert.equal(p.cause_source, "Stop inc-1, fix note");
  assert.deepEqual(p.source, { kind: "stop", id: "inc-1", label: "Stop on Cap press · E-101", href: "/incidents/inc-1" });
  assert.equal(p.title, "Fault E-101 on Cap press");
  const bare = prefillFromQuery(new URLSearchParams("machine=mach-press&cause_source=x"), () => "Cap press");
  assert.equal(bare.cause, null);
  assert.equal(bare.cause_source, null);
  assert.equal(bare.source.kind, "machine");
});

test("prefill refuses an off-site back link", () => {
  assert.equal(prefillFromQuery(new URLSearchParams("from=stop&stop=1&back=https://evil.test")).source.href, null);
  assert.equal(prefillFromQuery(new URLSearchParams("from=stop&stop=1&back=//evil.test")).source.href, null);
});

test("an order made from a stop is found again by that stop (the back-link)", () => {
  const o = order({ id: "x", source: { kind: "stop", id: "inc-1", label: "Stop", href: "/incidents/inc-1" } });
  assert.deepEqual(ordersForSource([o, order({ id: "y" })], "stop", "inc-1").map((r) => r.id), ["x"]);
  assert.deepEqual(ordersForSource([o], "stop", "inc-2"), []);
});

test("saved views: named, replaced by name, and bad storage is dropped", () => {
  const v = addView([], " Line 1 overdue ", { ...NO_FILTERS, line: "l1", overdue: true }, "v1");
  assert.equal(v[0].name, "Line 1 overdue");
  assert.equal(addView(v, "line 1 OVERDUE", NO_FILTERS, "v2").length, 1);
  assert.equal(addView(v, "  ", NO_FILTERS, "v3"), v);
  assert.deepEqual(readViews("junk"), []);
  assert.deepEqual(readViews([{ id: 1 }, { id: "a", name: "ok", filters: { status: "nonsense", overdue: true } }]),
    [{ id: "a", name: "ok", filters: { ...NO_FILTERS, overdue: true } }]);
  assert.deepEqual(readFilters(null), NO_FILTERS);
});

test("csv export: header, one row per order, formula text neutralised", () => {
  const csv = ordersToCsv([order({ title: '=HYPERLINK("x")', number: "RL-0007", assignee: MARIA })]);
  const [head, row] = csv.split("\r\n");
  assert.match(head, /^number,title,machine/);
  assert.match(row, /^RL-0007,"'=HYPERLINK/);
  assert.match(row, /Maria Gomez/);
});

test("next number continues the sequence", () => {
  assert.equal(nextNumber([]), "RL-0001");
  assert.equal(nextNumber([{ number: "RL-0009" }, { number: "RL-0003" }]), "RL-0010");
});
