import { test } from "node:test";
import assert from "node:assert/strict";
import { basicsBody, basicsErrors, checklist, isReady, mapLayout, moveItem, parseAssetCsv, splitList, stationNameProblem, stepFromParam } from "./logic";
import type { SetupMachine, SetupStation } from "./types";

const m = (name: string, extra: Partial<SetupMachine> = {}): SetupMachine => ({
  id: name, name, station_id: "s", position: 0, vendor: null, model: null, category: "other", catalog_number: null,
  serial: null, install_year: null, criticality_class: null, ...extra,
});
const st = (name: string, machines: SetupMachine[] = [], extra: Partial<SetupStation> = {}): SetupStation =>
  ({ id: name, name, position: 0, is_bottleneck: false, buffer_after: null, machines, ...extra });

test("moveItem reorders, clamps and ignores unknown items", () => {
  assert.deepEqual(moveItem(["a", "b", "c"], "a", 2), ["b", "c", "a"]);
  assert.deepEqual(moveItem(["a", "b", "c"], "c", 0), ["c", "a", "b"]);
  assert.deepEqual(moveItem(["a", "b", "c"], "b", 99), ["a", "c", "b"]);
  assert.deepEqual(moveItem(["a", "b"], "zz", 0), ["a", "b"]);
});

test("steps come from the url only when valid", () => {
  assert.equal(stepFromParam("3"), 3);
  assert.equal(stepFromParam("9"), 1);
  assert.equal(stepFromParam(null, 2), 2);
  assert.equal(stepFromParam("1.5"), 1);
});

test("products split on commas and new lines, unique ignoring case", () => {
  assert.deepEqual(splitList("Water 500 ml, water 500 ML;\n Juice ,"), ["Water 500 ml", "Juice"]);
});

test("basics form: name needed, rate above 0, stops need a name and 0-480 minutes", () => {
  const ok = { name: "Line 1", products: "Water", shift_pattern: "2x8", ideal_rate: "600", stops: [{ name: "Breaks", minutes: "30" }, { name: "", minutes: "" }] };
  assert.deepEqual(basicsErrors(ok), {});
  assert.deepEqual(basicsBody(ok), { name: "Line 1", products: ["Water"], shift_pattern: "2x8", ideal_rate_per_min: 600, planned_stops: [{ name: "Breaks", minutes_per_shift: 30 }] });
  assert.ok(basicsErrors({ ...ok, name: " " }).name);
  assert.ok(basicsErrors({ ...ok, ideal_rate: "0" }).ideal_rate);
  assert.ok(basicsErrors({ ...ok, ideal_rate: "fast" }).ideal_rate);
  assert.ok(basicsErrors({ ...ok, stops: [{ name: "", minutes: "5" }] })["stop-0"]);
  assert.ok(basicsErrors({ ...ok, stops: [{ name: "x", minutes: "900" }] })["stop-0"]);
});

test("station names are unique ignoring case", () => {
  assert.equal(stationNameProblem("Capper", ["Filler"]), null);
  assert.match(stationNameProblem("filler", ["Filler"]) ?? "", /already/);
  assert.ok(stationNameProblem("  ", []));
});

test("check list says what is set and missing, with the step that fixes it", () => {
  const empty = checklist({}, {}, [], []);
  assert.equal(isReady(empty), false);
  assert.deepEqual(empty.filter((c) => c.required).map((c) => c.key), ["stations", "machines"]);
  assert.equal(empty.find((c) => c.key === "owner")?.step, "people");

  const good = m("Filler 1", { vendor: "Krones AG", model: "Modulfill", criticality_class: "A" });
  const items = checklist({ products: ["Water"], shift_pattern: "2x8", ideal_rate_per_min: 600, planned_stops: [{ name: "Breaks", minutes_per_shift: 30 }] },
    { owner: { name: "Olga" } }, [st("Filler", [good], { is_bottleneck: true }), st("Capper")], [m("Orphan")]);
  const by = Object.fromEntries(items.map((c) => [c.key, c]));
  assert.ok(by.products.done && by.rate.done && by.stations.done && by.bottleneck.done && by.machines.done && by.owner.done);
  assert.ok(!by.empty_stations.done && by.empty_stations.detail.includes("Capper"));
  assert.ok(!by.unassigned.done && by.unassigned.detail.includes("Orphan"));
  assert.ok(!by.maintenance_lead.done);
  assert.equal(isReady(items), true);
});

test("asset list: finds columns by common names, any delimiter, quotes and BOM", () => {
  const csv = "﻿Area;Equipment;Manufacturer;Part Number;Year;Class;Constraint\nFiller;\"Filler 1; main\";Krones AG;1756-L61;2014;a;yes\nCapper;Capper 1;;;;;\n";
  const r = parseAssetCsv(csv);
  assert.deepEqual(r.problems, []);
  assert.equal(r.rows.length, 2);
  assert.deepEqual(r.rows[0], { station: "Filler", machine: "Filler 1; main", vendor: "Krones AG", model: null, catalog_number: "1756-L61", serial: null, install_year: 2014, criticality_class: "A", bottleneck: true });
  assert.equal(r.rows[1].station, "Capper");
});

test("asset list: says what is wrong instead of guessing", () => {
  assert.match(parseAssetCsv("Machine,Vendor\nFiller,Krones").problems[0], /station column/);
  assert.match(parseAssetCsv("Station,Vendor\nFiller,Krones").problems[0], /machine column/);
  assert.ok(parseAssetCsv("Station,Machine").problems.length);
  const r = parseAssetCsv("Station,Machine,Year,Criticality\nFiller,F1,abc,Z\n,F2,,\nCapper,C1,2019,B");
  assert.equal(r.rows.length, 1);
  assert.equal(r.problems.length, 3);   // two bad values on one row, one row without a station
  assert.deepEqual(r.ignored, []);
});

test("line map lays stations left to right with machines stacked, arrows between", () => {
  const l = mapLayout([st("Filler", [m("F1"), m("F2")], { is_bottleneck: true }), st("Capper", [m("C1")])]);
  assert.equal(l.nodes.length, 2);
  assert.ok(l.nodes[1].x > l.nodes[0].x + l.nodes[0].w);
  assert.equal(l.arrows.length, 1);
  assert.ok(l.nodes[0].machines[1].y > l.nodes[0].machines[0].y);
  assert.equal(l.nodes[0].bottleneck, true);
  assert.ok(l.width >= l.nodes[1].x + l.nodes[1].w);
  assert.equal(mapLayout([]).nodes.length, 0);
});
