import { test } from "node:test";
import assert from "node:assert/strict";
import type { PmTask } from "../pm/types";
import { dueByMachine, isDueNow, pmDue } from "./pm-due";

const T = (o: Partial<PmTask>): PmTask => ({
  id: "t", machine_id: "m1", machine_name: "Cap press", line_id: "l", title: "Grease", kind: "lubrication",
  interval_days: 30, interval_hours: null, failure_mode: null, fault_codes: [], source: "cmms", external_id: null,
  status: "active", citation: null, last_done_at: "2026-11-08T09:00:00Z", review_reason: null, reviewed_at: null, created_at: "2026-01-01T00:00:00Z", ...o,
});

test("due date = last done + interval days (UTC days)", () => {
  assert.deepEqual(pmDue(T({}), "2026-12-08T15:00:00Z"), { state: "today", dueOn: "2026-12-08", daysLate: 0 });
  assert.deepEqual(pmDue(T({}), "2026-12-10"), { state: "overdue", dueOn: "2026-12-08", daysLate: 2 });
  assert.equal(pmDue(T({}), "2026-12-03").state, "soon");
  assert.equal(pmDue(T({}), "2026-11-20").state, "later");
  assert.equal(pmDue(T({ last_done_at: null }), "2026-12-08").state, "never_done");
  assert.equal(pmDue(T({ interval_days: null, interval_hours: 500 }), "2026-12-08").state, "by_hours");
  assert.equal(pmDue(T({ interval_days: null }), "2026-12-08").state, "no_interval");
  assert.ok(isDueNow("overdue") && isDueNow("today") && isDueNow("never_done") && !isDueNow("soon"));
});

test("roll-up per machine: only active tasks, machines with work due now first", () => {
  const rows = dueByMachine([
    T({ id: "a", machine_id: "m1" }),
    T({ id: "b", machine_id: "m2", machine_name: "Filler", last_done_at: "2026-10-01T00:00:00Z" }),
    T({ id: "c", machine_id: "m2", machine_name: "Filler", status: "suggested" }),
    T({ id: "d", machine_id: "m3", machine_name: "Robot", last_done_at: "2026-12-01T00:00:00Z" }),
  ], "2026-12-08");
  assert.deepEqual(rows.map((r) => [r.machineName, r.overdue, r.today, r.soon, r.tasks]), [
    ["Filler", 1, 0, 0, 1], ["Cap press", 0, 1, 0, 1], ["Robot", 0, 0, 0, 1],
  ]);
});
