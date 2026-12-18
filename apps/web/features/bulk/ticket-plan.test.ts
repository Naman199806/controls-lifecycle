import assert from "node:assert/strict";
import { test } from "node:test";
import { changeFor, undoPlan } from "../tickets/bulk";
import { applyBulk } from "../tickets/logic";
import { ME, PEOPLE, seedTickets } from "../tickets/seed";
import { mergePlans, summaryText } from "./logic";
import { planTickets, statusChoices, ticketActions } from "./ticket-plan";

const NOW = new Date("2026-12-14T09:00:00Z");
const all = seedTickets(NOW);
const open = all.filter((t) => t.status !== "done" && t.status !== "verified").slice(0, 3);
const ids = open.map((t) => t.id);

test("dialog values become ticket actions in a fixed order, with the reason a status carries", () => {
  const a = ticketActions({ status: "waiting:parts", priority: "urgent", assignee: "u-maria", due: null, label: "pm" }, PEOPLE);
  assert.deepEqual(a.map((x) => x.action), ["assign", "due", "priority", "label", "status"]);
  assert.deepEqual(a[0], { action: "assign", assignee: { id: "u-maria", name: "Maria Gomez" } });
  assert.deepEqual(a[1], { action: "due", due_on: null });
  assert.deepEqual(a[4], { action: "status", status: "waiting", wait_reason: "parts" });
  assert.deepEqual(ticketActions({ status: "done:fixed" }, PEOPLE)[0], { action: "status", status: "done", close_reason: "fixed" });
  assert.deepEqual(ticketActions({ assignee: null }, PEOPLE)[0], { action: "assign", assignee: null });
  assert.ok(statusChoices().some((c) => c.value === "done:fixed") && !statusChoices().some((c) => c.value === "done:duplicate"));
});

test("priority is a bulk action: it changes, and undo puts it back", () => {
  const t = { ...open[0], priority: "low" as const };
  const a = { action: "priority", priority: "urgent" } as const;
  assert.deepEqual(changeFor(a, t), { kind: "priority", to: "urgent" });
  assert.equal(changeFor({ action: "priority", priority: "low" }, t), null);
  const made = applyBulk([t], new Set([t.id]), { kind: "priority", to: "urgent" }, ME, NOW.toISOString(), () => "e1").tickets;
  assert.equal(made[0].priority, "urgent");
  assert.deepEqual(undoPlan(a, [t], made, made).changes, [{ id: t.id, change: { kind: "priority", to: "low" } }]);
  assert.equal(undoPlan(a, [t], made, [{ ...made[0], priority: "high" }]).skipped.length, 1);   // changed since: left alone
});

test("the preview of several fields lists every change per ticket and changes nothing", () => {
  const before = JSON.stringify(all);
  const plan = planTickets(all, ids, ticketActions({ priority: "urgent", due: "2027-01-15" }, PEOPLE));
  assert.equal(JSON.stringify(all), before);
  assert.equal(plan.rows.length, 3);
  const row = plan.rows.find((r) => r.changes.some((c) => c.field === "priority"));
  assert.ok(row);
  assert.deepEqual(row.changes.find((c) => c.field === "due")?.after, "2027-01-15");
  assert.ok(plan.summary.will_change >= 1);
  assert.ok(summaryText(plan.summary, { one: "ticket", many: "tickets" }).includes("will change"));
});

test("a ticket the rules refuse is skipped with the reason, the others still go ahead", () => {
  const waits = { ...open[0], id: "x1", status: "todo" as const, wait_reason: null };
  const plan = planTickets([waits, open[1]], ["x1", open[1].id], [{ action: "status", status: "waiting" }]);   // waiting needs a reason
  const refused = plan.rows.find((r) => r.id === "x1");
  assert.ok(refused?.skipped?.includes("waiting for"), "waiting with no reason is refused, in words");
  assert.ok(plan.skipped.some((s) => s.id === "x1"));
  assert.equal(plan.summary.skipped, plan.skipped.length);
});

test("two one-field previews merge so each ticket lists both", () => {
  const a = planTickets(all, ids, [{ action: "priority", priority: "urgent" }]);
  const b = planTickets(all, ids, [{ action: "due", due_on: "2027-02-01" }]);
  const m = mergePlans([a, b]);
  const both = m.rows.find((r) => r.changes.length === 2);
  assert.ok(both);
});
