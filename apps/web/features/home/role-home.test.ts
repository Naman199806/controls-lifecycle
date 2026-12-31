import assert from "node:assert/strict";
import { test } from "node:test";
import type { KpiOee } from "../kpis/types";
import { lineOwnerCards, lineToLookAt, maintenanceCards, managerCards, repeatFaults, sparesAtRisk, weekVsBaseline, type LineWeek, type StopLite } from "./role-home";

const day = (m: number): KpiOee => ({ key: "d", label: "d", availability: null, performance: null, quality: null, oee: null, formula: {}, warnings: [], source: "t",
  inputs: { unplanned_downtime_minutes: m, planned_production_minutes: 400 } } as unknown as KpiOee);
const line = (id: string, week: number, base: number | null, hasData = true): LineWeek => ({ lineId: id, lineName: id.toUpperCase(), weekMinutes: week, baselineMinutes: base, hasData });
const stop = (id: string, o: Partial<StopLite> = {}): StopLite => ({ id, title: `Stop ${id}`, href: `/incidents/${id}`, owner_id: null, machine_id: "m1", fault_code: "F1", machine_name: "Filler", status: "open", ...o });

test("weekVsBaseline: last 7 days against the earlier daily average x 7", () => {
  const trend = [...Array(14).fill(10), ...Array(7).fill(30)].map(day);
  assert.deepEqual(weekVsBaseline(trend), { weekMinutes: 210, baselineMinutes: 70 });
  assert.equal(weekVsBaseline(Array(10).fill(10).map(day)).baselineMinutes, null);
});

test("the line to look at is the one furthest over its baseline", () => {
  assert.equal(lineToLookAt([line("a", 100, 90), line("b", 120, 60), line("c", 500, null, false)])?.lineId, "b");
  assert.equal(lineToLookAt([line("a", 10, null), line("b", 20, null)])?.lineId, "b");
  assert.equal(lineToLookAt([line("c", 5, 5, false)]), null);
});

test("manager: three cards, each with one action", () => {
  const cards = managerCards([line("a", 100, 90), line("b", 120, 60)], { plan_id: "p1", plant: "P", line: "B", status: "amber", status_reason: "Data gap.", week: 2, weeks_total: 4 });
  assert.deepEqual(cards.map((c) => c.key), ["downtime", "look-at", "pilot"]);
  assert.equal(cards[0].value, "220 min");
  assert.match(cards[0].detail, /70 min more than the usual 150 min/);
  assert.equal(cards[1].value, "B");
  assert.equal(cards[1].action.href, "/lines/b/story");
  assert.equal(cards[2].value, "Watch");
  assert.equal(managerCards([], null)[2].value, "No pilot running");
  assert.deepEqual(managerCards([], undefined).map((c) => c.key).includes("pilot"), false);   // not theirs to read (brief 386)
});

test("maintenance: stops, repeat faults, spares at risk", () => {
  const stops = [stop("1"), stop("2", { owner_id: "u" }), stop("3", { status: "closed" })];
  assert.equal(repeatFaults(stops).length, 1);
  assert.equal(repeatFaults(stops)[0].count, 3);
  assert.equal(sparesAtRisk([{ catalog_number: "X", priority: "critical", shortfall: 1, max_criticality: 5 }, { catalog_number: "Y", priority: "low", shortfall: 1, max_criticality: 1 }, { catalog_number: "Z", priority: "high", shortfall: 0, max_criticality: 4 }]).length, 1);
  const cards = maintenanceCards(stops, [{ owner_id: null }, { owner_id: "u" }], [{ catalog_number: "X", priority: "critical", shortfall: 1, max_criticality: 5 }]);
  assert.deepEqual(cards.map((c) => c.key), ["stops", "repeats", "spares"]);
  assert.equal(cards[0].value, "2");
  assert.match(cards[0].detail, /1 assigned, 1 unassigned\. 2 work orders open \(1 unassigned\)/);
  assert.equal(cards[0].action.href, "/incidents/1", "the unassigned stop comes first");
  assert.equal(cards[1].action.label, "Review 1 item");
  assert.equal(cards[2].action.label, "Review 1 item");
});

test("line owner: minutes lost, biggest loss with its fix, open stops; and no line", () => {
  const cards = lineOwnerCards({ lineId: "l1", lineName: "Filler 1", hasData: true, todayMinutes: 25, weekMinutes: 140, topLoss: { label: "Jam", minutes: 80 }, nextStep: { title: "Fit a guard" }, openStops: [stop("9")] });
  assert.equal(cards[0].value, "25 min today");
  assert.match(cards[1].detail, /80 min this week\. Next step: Fit a guard/);
  assert.equal(cards[1].action.href, "/lines/l1/proposals");
  assert.equal(cards[2].action.label, "Open the stop");
  assert.equal(lineOwnerCards(null).length, 3);
});
