import { test } from "node:test";
import assert from "node:assert/strict";
import { buildChecklist, quietReason, sortPilots, trust } from "./checklist";
import { emptyFacts, liveFacts } from "./checklist-mock";
import type { PilotHealthRow } from "./checklist-types";

const byKey = (f = emptyFacts()) => Object.fromEntries(buildChecklist(f).items.map((i) => [i.key, i]));

test("an empty plant has ten items, all to do, each with a missing text and one button", () => {
  const c = buildChecklist({ ...emptyFacts(), plant_name: "" });
  assert.equal(c.total, 10);
  assert.equal(c.done, 0);
  assert.equal(c.live, false);
  for (const i of c.items) { assert.ok(i.missing, i.key); assert.ok(i.action.href.startsWith("/"), i.key); assert.ok(i.action.label); }
  assert.equal(c.next?.key, "plant_shifts");
});

test("plant and shifts: the plant name alone is partial, a shift pattern makes it done", () => {
  assert.equal(byKey().plant_shifts.status, "partial");
  assert.equal(byKey({ ...emptyFacts(), shift_count: 2 }).plant_shifts.status, "done");
  assert.equal(byKey({ ...emptyFacts(), shift_count: 2 }).plant_shifts.missing, null);
});

test("machine records: every critical machine needs 6 of 9; none critical is to do", () => {
  const f = { ...emptyFacts(), class_a_total: 4 };
  assert.equal(byKey(f).machine_records.status, "todo");
  assert.equal(byKey({ ...f, class_a_ready: 3 }).machine_records.status, "partial");
  assert.match(byKey({ ...f, class_a_ready: 3 }).machine_records.missing!, /1 critical machine still under 6 of 9/);
  assert.equal(byKey({ ...f, class_a_ready: 4 }).machine_records.status, "done");
  assert.equal(byKey({ ...emptyFacts(), class_a_total: 0, class_a_ready: 0 }).machine_records.status, "todo");
});

test("team owners: a team without owners on the critical machines is partial", () => {
  const f = { ...emptyFacts(), class_a_total: 3, teams_total: 2 };
  assert.equal(byKey(f).team_owners.status, "partial");
  assert.equal(byKey({ ...f, class_a_with_owner: 3 }).team_owners.status, "done");
  assert.equal(byKey({ ...f, teams_total: 0, class_a_with_owner: 3 }).team_owners.status, "partial");
});

test("data connected needs a mapped connection, mapped signals and a live value", () => {
  const f = emptyFacts();
  assert.equal(byKey(f).data_connected.status, "todo");
  assert.equal(byKey({ ...f, connections_mapped: 1 }).data_connected.status, "partial");
  assert.match(byKey({ ...f, connections_mapped: 1 }).data_connected.missing!, /no signal is mapped/);
  assert.match(byKey({ ...f, connections_mapped: 1, signals_mapped: 4 }).data_connected.missing!, /no signal has sent a value/);
  assert.equal(byKey({ ...f, connections_mapped: 1, signals_mapped: 4, signals_live: 4 }).data_connected.status, "done");
});

test("first downtime and first ticket follow their own facts", () => {
  const f = emptyFacts();
  assert.equal(byKey(f).first_downtime.status, "todo");
  assert.equal(byKey({ ...f, first_downtime_minutes: 0 }).first_downtime.status, "done", "zero minutes is still a computed number");
  assert.equal(byKey({ ...f, tickets_routed: 1 }).first_ticket.status, "partial");
  assert.match(byKey({ ...f, tickets_routed: 1 }).first_ticket.missing!, /nobody has accepted/);
  assert.equal(byKey({ ...f, tickets_routed: 1, tickets_accepted: 1 }).first_ticket.status, "done");
});

test("line book needs all three key facts; people need two invited in two roles", () => {
  const f = emptyFacts();
  assert.equal(byKey({ ...f, book_owner_set: true }).line_book.status, "partial");
  assert.match(byKey({ ...f, book_owner_set: true }).line_book.missing!, /the bottleneck station, fault codes or documents/);
  assert.equal(byKey({ ...f, book_owner_set: true, book_bottleneck_set: true, book_has_fault_codes_or_docs: true }).line_book.status, "done");
  assert.equal(byKey({ ...f, people_invited: 1, roles_in_use: 1 }).people_invited.status, "partial");
  assert.equal(byKey({ ...f, people_invited: 3, roles_in_use: 1 }).people_invited.status, "partial");
  assert.equal(byKey({ ...f, people_invited: 3, roles_in_use: 3 }).people_invited.status, "done");
});

test("the buttons point at the line when there is one, and at the lines list when there is none", () => {
  assert.equal(byKey({ ...emptyFacts(), line_id: null }).data_connected.action.href, "/lines");
  assert.equal(byKey({ ...emptyFacts(), line_id: "L1" }).data_connected.action.href, "/lines/L1/data");
  assert.equal(byKey({ ...emptyFacts(), line_id: "L1", lines_total: 1 }).first_line.action.href, "/lines/L1/setup");
  assert.equal(byKey({ ...emptyFacts(), line_id: null }).first_line.action.href, "/lines/new");
});

test("all green on simulated data is a rehearsal, never 'live'", () => {
  const sim = buildChecklist(liveFacts({ data_simulated: true }));
  assert.equal(sim.allDone, true);
  assert.equal(sim.live, false);
  assert.ok(sim.items.filter((i) => i.simulated).length >= 3);
  const real = buildChecklist(liveFacts({ data_simulated: false, shifts_with_data: 5 }));
  assert.equal(real.allDone, true);
  assert.equal(real.live, true);
  assert.equal(real.items.some((i) => i.simulated), false);
});

test("trust: first shift, not yet trusted, until 5 shifts of data", () => {
  assert.equal(trust(0).label, "No shift of data yet");
  assert.equal(trust(1).label, "First shift, not yet trusted");
  assert.equal(trust(1, true).label, "First shift, not yet trusted (simulated)");
  assert.equal(trust(4).level, "building");
  assert.equal(trust(4).label, "4 of 5 shifts, not yet trusted");
  assert.equal(trust(5).level, "trusted");
  assert.equal(trust(12).label, "12 shifts of data");
});

test("quiet pilots: two days without data, or never any after day one", () => {
  assert.equal(quietReason(0, 10), null);
  assert.equal(quietReason(1, 10), null);
  assert.equal(quietReason(2, 10), "No data for 2 days");
  assert.equal(quietReason(null, 0), null);
  assert.equal(quietReason(null, 3), "No data has ever arrived");
});

test("pilots list quiet ones first, then the longest silence", () => {
  const row = (plant: string, days: number | null, quiet: boolean): PilotHealthRow => ({
    plan_id: plant, tenant: "T", plant, line: "L", days_since_data: days, open_tickets: 0, people_active_week: 0, oee_pct: null,
    downtime_minutes_week: null, shifts_with_data: 0, quiet, quiet_reason: null, simulated: false,
  });
  const sorted = sortPilots([row("B", 0, false), row("C", 3, true), row("A", 9, true)]);
  assert.deepEqual(sorted.map((r) => r.plant), ["A", "C", "B"]);
});
