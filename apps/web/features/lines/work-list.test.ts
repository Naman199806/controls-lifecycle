import { test } from "node:test";
import assert from "node:assert/strict";
import { buildWorkList, chipCounts, DEFAULT_WORK_FILTER, filterWork, inThisWeek, workAnswer } from "./work-list";
import type { ActionItem, Incident } from "../incidents/types";
import type { PmTask } from "../pm/types";
import type { WorkOrder } from "../work-orders/types";

const TODAY = "2026-12-10T12:00:00Z";
const machines = [{ id: "m1", name: "Filler" }, { id: "m2", name: "Capper" }];
const inc = (x: Partial<Incident>): Incident => ({
  id: "i1", title: "Filler jam", status: "open", severity: 1, severity_label: "Line down", fault_code: "E-101", machine_id: "m1", machine_name: "Filler",
  line_id: "l1", line_name: "Line 1", started_at: "2026-12-09T06:00:00Z", resolved_at: null, closed_at: null, downtime_event_id: null, opened_by: null,
  owner_id: "u-me", summary: null, fix_text: null, created_at: "", updated_at: "", href: "/incidents/i1", links: { machine: null, fault_code: null, downtime: null }, ...x,
});
const wo = (x: Partial<WorkOrder>): WorkOrder => ({
  id: "w1", external_id: "WO-1", opened_at: "2026-12-08T08:00:00Z", closed_at: null, asset_ref: null, part_ref: null, raw_part_ref: null,
  description: "Replace belt", failure_code: null, downtime_minutes: 30, type: "corrective", is_failure: true, machine_id: "m2", device_id: null,
  match_status: "matched", match_method: null, match_reason: null, source_file: null, source_format: null, source_row: null, ...x,
});
const pm = (x: Partial<PmTask>): PmTask => ({
  id: "p1", machine_id: "m2", machine_name: "Capper", line_id: "l1", title: "Lubricate chain", kind: "lubrication" as PmTask["kind"], interval_days: 7,
  interval_hours: null, failure_mode: null, fault_codes: [], source: "manual" as PmTask["source"], external_id: null, status: "active" as PmTask["status"],
  citation: null, last_done_at: "2026-11-30T00:00:00Z", review_reason: null, reviewed_at: null, created_at: "", ...x,
});
const act = (x: Partial<ActionItem>): ActionItem => ({
  id: "a1", incident_id: "i1", incident_title: "Filler jam", incident_href: "/incidents/i1", machine_id: "m1", kind: "corrective" as ActionItem["kind"],
  title: "Replace sensor", owner_id: null, due_on: "2026-12-12", status: "open", source_event_id: null, deferred_reason: null, work_order_id: null,
  work_order_external_id: null, created_at: "2026-12-09T00:00:00Z", ...x,
} as ActionItem);

const list = () => buildWorkList({
  lineId: "l1", machines, today: TODAY,
  incidents: [inc({}), inc({ id: "i2", title: "Old stop", status: "resolved", started_at: "2026-11-01T00:00:00Z", owner_id: null }),
    inc({ id: "i3", title: "Other line", line_id: "l9", machine_id: "m9" })],
  workOrders: [wo({}), wo({ id: "w2", description: "Closed one", closed_at: "2026-12-08T09:00:00Z" }), wo({ id: "w3", machine_id: "m9" })],
  pms: [pm({}), pm({ id: "p2", title: "Later PM", last_done_at: "2026-12-09T00:00:00Z", interval_days: 90 }), pm({ id: "p3", title: "Retired", status: "retired" as PmTask["status"] })],
  actions: [act({}), act({ id: "a2", title: "Done already", status: "done" })],
});

test("one list for the line: stops, work orders, PMs due and actions; other lines and finished PMs left out", () => {
  const l = list();
  assert.deepEqual(l.map((i) => i.title), ["Filler jam", "Lubricate chain", "Replace belt", "Replace sensor", "Old stop", "Closed one"]);
  assert.deepEqual(l.map((i) => i.kind), ["stop", "pm", "work_order", "action", "stop", "work_order"]);
  assert.equal(l[1].detail, "Overdue 3 days");
  assert.equal(l[0].href, "/incidents/i1");
  assert.equal(l[2].href, "/machines/m2/work-orders");
  assert.equal(l[1].href, "/machines/m2/pm?view=tasks");
  assert.equal(l[3].detail, "Due 2026-12-12");
});

test("chips: open (default), mine, this week, by machine", () => {
  const l = list();
  assert.deepEqual(filterWork(l, DEFAULT_WORK_FILTER, "u-me", TODAY).map((i) => i.title), ["Filler jam", "Lubricate chain", "Replace belt", "Replace sensor"]);
  assert.deepEqual(filterWork(l, { ...DEFAULT_WORK_FILTER, mine: true }, "u-me", TODAY).map((i) => i.title), ["Filler jam"]);
  assert.deepEqual(filterWork(l, { ...DEFAULT_WORK_FILTER, mine: true }, null, TODAY), [], "no one signed in: nothing is mine");
  assert.deepEqual(filterWork(l, { ...DEFAULT_WORK_FILTER, machineId: "m2" }, null, TODAY).map((i) => i.title), ["Lubricate chain", "Replace belt"]);
  assert.deepEqual(filterWork(l, { open: false, mine: false, thisWeek: true, machineId: null }, null, TODAY).map((i) => i.title),
    ["Filler jam", "Lubricate chain", "Replace belt", "Replace sensor", "Closed one"]);
  assert.deepEqual(chipCounts(l, DEFAULT_WORK_FILTER, "u-me", TODAY), { open: 4, mine: 1, thisWeek: 4 });
});

test("this week: the last 7 days and the next 7, bad dates never match", () => {
  assert.equal(inThisWeek("2026-12-04T00:00:00Z", TODAY), true);
  assert.equal(inThisWeek("2026-12-03T00:00:00Z", TODAY), false);
  assert.equal(inThisWeek("2026-12-17", TODAY), true);
  assert.equal(inThisWeek("2026-12-18", TODAY), false);
  assert.equal(inThisWeek("not a date", TODAY), false);
  assert.equal(inThisWeek(null, TODAY), false);
});

test("the answer counts what is open, by kind", () => {
  assert.equal(workAnswer(list()), "4 open: 1 stop, 1 PM due, 1 work order, 1 follow-up action.");
  assert.equal(workAnswer([]), "Nothing open on this line.");
});
