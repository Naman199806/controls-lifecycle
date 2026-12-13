import assert from "node:assert/strict";
import { test } from "node:test";
import type { Incident } from "../incidents/types";
import type { Order } from "../work-orders/orders-types";
import type { WorkOrder } from "../work-orders/types";
import { doneAt, fixesThisMonth, isFix } from "./fixes";
import { toStopEvents } from "./events";
import { pastFix } from "./likely-cause";

const P = { id: "me", name: "You" };
const order = (o: Partial<Order>): Order => ({
  id: "o1", number: "RL-0001", title: "Re-aim the infeed sensor", machine_id: "m1", machine_name: "Filler", line_id: "l1", line_name: "Line 1",
  status: "open", priority: "high", assignee: P, due_on: null, created_at: "2026-12-02T08:00:00Z", created_by: P, updated_at: "2026-12-02T08:00:00Z",
  source: { kind: "fault", id: "JAM", label: "Fault JAM", href: null }, fault_code: "JAM", stop_minutes: null, cause: null, cause_source: null,
  activity: [], ...o,
});

test("a fix is a fault order with a machine", () => {
  assert.ok(isFix(order({})));
  assert.ok(!isFix(order({ source: { kind: "manual", id: null, label: "x", href: null } })));
  assert.ok(!isFix(order({ machine_id: null })));
});

test("done time comes from the status activity, not from later edits", () => {
  const o = order({ status: "done", updated_at: "2026-12-09T00:00:00Z", activity: [
    { id: "a", at: "2026-12-05T10:00:00Z", by: P, text: "Status: In progress → Done" }, { id: "b", at: "2026-12-09T00:00:00Z", by: P, text: "Note" }] });
  assert.equal(doneAt(o), "2026-12-05T10:00:00Z");
  assert.equal(doneAt(order({ status: "in_progress" })), null);
});

test("fixes this month: this month's, scoped, newest first", () => {
  const a = order({ id: "a" });
  const old = order({ id: "old", created_at: "2026-10-01T08:00:00Z" });
  const oldDone = order({ id: "oldDone", created_at: "2026-10-01T08:00:00Z", status: "done", activity: [{ id: "x", at: "2026-12-03T00:00:00Z", by: P, text: "Status: Open → Done" }] });
  const other = order({ id: "other", line_id: "l2" });
  const list = fixesThisMonth([old, a, oldDone, other], "2026-12-13T00:00:00Z", { lineId: "l1" });
  assert.deepEqual(list.map((o) => o.id), ["a", "oldDone"]);
});

const wo = (o: Partial<WorkOrder>): WorkOrder => ({ id: "w", external_id: "W", opened_at: "2026-12-01T08:00:00Z", closed_at: null, asset_ref: null, part_ref: null, raw_part_ref: null,
  description: null, failure_code: "JAM", downtime_minutes: 20, type: "corrective", is_failure: true, machine_id: "m1", device_id: null, match_status: "matched",
  match_method: null, match_reason: null, source_file: null, source_format: null, source_row: null, ...o } as WorkOrder);
const inc = (o: Partial<Incident>): Incident => ({ id: "i1", title: "Filler jam", status: "closed", severity: 2, severity_label: "", fault_code: "JAM", machine_id: "m1", machine_name: "Filler",
  line_id: "l1", line_name: "L", started_at: "2026-12-03T08:00:00Z", resolved_at: "2026-12-03T08:30:00Z", closed_at: null, downtime_event_id: null, opened_by: null, owner_id: null,
  summary: null, fix_text: null, created_at: "", updated_at: "", href: "/incidents/i1", links: {} as Incident["links"], ...o });

test("stop events: work orders plus incidents, the same stop counted once", () => {
  const ev = toStopEvents([wo({}), wo({ is_failure: false, type: "preventive" })], [inc({ started_at: "2026-12-01T08:20:00Z" }), inc({})]);
  assert.equal(ev.length, 2);
  assert.equal(ev[1].minutes, 30);
  assert.deepEqual(ev[1].faults, ["JAM", "Filler jam"]);
});

test("likely cause: newest fix written for this fault on this machine, with its source", () => {
  const list = [inc({ id: "a", fix_text: "Cleaned the sensor", started_at: "2026-10-01T00:00:00Z" }), inc({ id: "b", fix_text: "Re-aimed the sensor", started_at: "2026-11-01T00:00:00Z", href: "/incidents/b" }),
    inc({ id: "c", fix_text: "Other machine", machine_id: "m2", started_at: "2026-12-01T00:00:00Z" }), inc({ id: "d", fix_text: null })];
  const p = pastFix(list, "jam", "m1");
  assert.equal(p?.text, "Re-aimed the sensor");
  assert.equal(p?.href, "/incidents/b");
  assert.match(p!.source, /2026-11-01/);
  assert.equal(pastFix(list, "CAPJAM", "m1"), null);
});

import { checkFix } from "./check";
import { demoStopEvents } from "./demo";

test("demo stop log gives the demo's biggest loss a before, so a fix made today reads Too early", () => {
  const ev = demoStopEvents("mach-press", "2026-12-13T10:00:00Z");
  const r = checkFix({ fault: "Cap jam", doneAt: "2026-12-13T10:00:00Z", now: "2026-12-13T11:00:00Z", events: ev });
  assert.equal(r.state, "too_early");
  assert.equal(r.text, "Too early: 0 of 14 days. 0 repeats so far (was 9 in 14 days).");
});
