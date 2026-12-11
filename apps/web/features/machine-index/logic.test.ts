import { test } from "node:test";
import assert from "node:assert/strict";
import { COPY, filterMachines, lineChoices, machineHref, type IndexMachine } from "./logic";

const rows: IndexMachine[] = [
  { id: "m2", name: "Capper", lineId: "l1", lineName: "Filler line 1", plantName: "Akron" },
  { id: "m1", name: "Filler", lineId: "l1", lineName: "Filler line 1", plantName: "Akron" },
  { id: "m3", name: "Labeler", lineId: "l2", lineName: "Line 2", plantName: "Toledo" },
];

test("links: the machine page, or the machine's HMI setup", () => {
  assert.equal(machineHref("machines", "a b"), "/machines/a%20b");
  assert.equal(machineHref("hmi", "m1"), "/hmi/setup/m1");
});

test("search matches machine, line and plant, every word; ordered by plant, line, name", () => {
  assert.deepEqual(filterMachines(rows, "", null).map((r) => r.id), ["m2", "m1", "m3"]);
  assert.deepEqual(filterMachines(rows, "cap", null).map((r) => r.id), ["m2"]);
  assert.deepEqual(filterMachines(rows, "TOLEDO lab", null).map((r) => r.id), ["m3"]);
  assert.deepEqual(filterMachines(rows, "akron nothing", null), []);
});

test("line filter, and the line choices", () => {
  assert.deepEqual(filterMachines(rows, "", "l2").map((r) => r.id), ["m3"]);
  assert.deepEqual(lineChoices(rows), [{ id: "l1", label: "Akron · Filler line 1" }, { id: "l2", label: "Toledo · Line 2" }]);
});

test("the empty states say how to add one", () => {
  assert.match(COPY.machines.emptyBody, /Equipment/);
  assert.match(COPY.hmi.emptyBody, /Add a machine/);
});
