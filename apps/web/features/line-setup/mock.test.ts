import { test } from "node:test";
import assert from "node:assert/strict";
import * as M from "./mock";

let n = 0;
const mid = () => `m-${++n}`;
const fresh = () => { const s = M.emptyState(); M.startLine(s, "l1", "p1", "Line 1"); return s; };

test("stations keep their id when renamed or reordered, and a station with machines cannot be removed", () => {
  const s = fresh();
  const a = M.saveStations(s, "l1", [{ name: "Filler", is_bottleneck: true }, { name: "Capper" }]).stations;
  const [filler, capper] = a;
  M.addMachine(s, "l1", { name: "Filler 1", station_id: filler.id }, mid());
  const b = M.saveStations(s, "l1", [{ id: capper.id, name: "Capper 2" }, { id: filler.id, name: "Filler", is_bottleneck: true }]).stations;
  assert.deepEqual(b.map((x) => [x.id, x.name]), [[capper.id, "Capper 2"], [filler.id, "Filler"]]);
  assert.equal(b[1].machines.length, 1);
  assert.throws(() => M.saveStations(s, "l1", [{ id: capper.id, name: "Capper 2" }]), /cannot be removed/);
  assert.equal(M.saveStations(s, "l1", [{ id: filler.id, name: "Filler" }]).stations.length, 1);   // the empty one may go
});

test("one bottleneck, unique names", () => {
  const s = fresh();
  assert.throws(() => M.saveStations(s, "l1", [{ name: "A", is_bottleneck: true }, { name: "B", is_bottleneck: true }]), /one bottleneck/);
  assert.throws(() => M.saveStations(s, "l1", [{ name: "A" }, { name: "a" }]), /Two stations/);
});

test("machines: full vendor, catalog number tidied, several per station, move keeps history fields", () => {
  const s = fresh();
  const [st, st2] = M.saveStations(s, "l1", [{ name: "Filler" }, { name: "Capper" }]).stations;
  const m1 = M.addMachine(s, "l1", { name: "PLC", station_id: st.id, vendor: "rockwell", catalog_number: " 1756-l61 ", serial: "S1", criticality_class: "A" }, mid());
  M.addMachine(s, "l1", { name: "Filler 1", station_id: st.id }, mid());
  assert.deepEqual([m1.vendor, m1.catalog_number], ["Rockwell Automation", "1756-L61"]);
  assert.deepEqual(M.toSetup(s.lines.l1).stations[0].machines.map((x) => x.position), [0, 1]);
  const moved = M.updateMachine(s, m1.id, { station_id: st2.id, model: "L61" });
  assert.deepEqual([moved.station_id, moved.serial, moved.id], [st2.id, "S1", m1.id]);
  assert.throws(() => M.addMachine(s, "l1", { name: "x", station_id: st.id, install_year: 1800 }, mid()), /year/);
});

test("finish needs a station and a machine; save-as-you-go remembers the furthest step", () => {
  const s = fresh();
  assert.throws(() => M.finish(s, "l1"), /Stations/);
  M.saveBasics(s, "l1", { products: ["Water"] }, 2);
  assert.equal(M.toSetup(s.lines.l1).step, 2);
  M.saveBasics(s, "l1", { name: "Line 1b" }, 1);
  assert.equal(M.toSetup(s.lines.l1).step, 2);
  assert.equal(M.toSetup(s.lines.l1).line_name, "Line 1b");
  const st = M.saveStations(s, "l1", [{ name: "Filler" }]).stations[0];
  M.addMachine(s, "l1", { name: "Filler 1", station_id: st.id }, mid());
  assert.ok(M.finish(s, "l1").finished_at);
  assert.deepEqual(M.unfinished(s), []);
});

test("import groups rows by station; sample is labelled; copy leaves the template alone and drops serials", () => {
  const s = fresh();
  const r = M.importRows(s, "l1", M.SAMPLE_ROWS, mid, true);
  assert.equal(r.added, 7);
  assert.equal(r.setup.sample, true);
  assert.deepEqual(r.setup.stations.map((x) => x.name).slice(0, 3), ["Depalletizer", "Filler", "Capper"]);
  assert.equal(r.setup.stations[1].is_bottleneck, true);
  assert.equal(r.setup.stations[1].machines.length, 2);
  const c = M.copyLine(s, "l1", "l2", "p1", "Copy", mid);
  assert.equal(c.sample, false);
  assert.equal(c.stations.length, 6);
  assert.ok(c.stations.every((x) => x.machines.every((m) => m.serial === null)));
  assert.notEqual(c.stations[0].id, r.setup.stations[0].id);
  assert.equal(M.toSetup(s.lines.l1).stations[0].machines[0].serial, "SAMPLE-0001");
});
