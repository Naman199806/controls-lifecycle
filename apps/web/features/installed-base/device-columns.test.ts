import { test } from "node:test";
import assert from "node:assert/strict";
import { filterRows, sortRows, toCsv } from "../../components/ui/data-table/logic";
import { deviceColumns } from "./device-columns";
import type { Device } from "../../lib/types";

const d = (name: string, o: Partial<Device>) => ({ name, catalog_number: "1756-IB16", slot: null, series: null, firmware: null, address: null, inhibited: false, ...o }) as unknown as Device;
const rows = [d("Out1", { slot: 3, catalog_number: "1756-OB16E" }), d("In1", { slot: 1, inhibited: true }), d("Cpu", { slot: 0, catalog_number: "1756-L61" })];
const status = { "1756-L61": "discontinued", "1756-OB16E": "end_of_life", "1756-IB16": "active" } as const;
const cols = deviceColumns({ statusOf: (x) => status[x.catalog_number as keyof typeof status], spareOf: (x) => (x.name === "Out1" ? "no_spare" : x.name === "In1" ? "exact" : null) });

test("devices sort worst status first when ascending", () => {
  assert.deepEqual(sortRows(rows, cols, { id: "status", dir: "asc" }).map((x) => x.name), ["Cpu", "Out1", "In1"]);
  assert.deepEqual(sortRows(rows, cols, { id: "slot", dir: "asc" }).map((x) => x.name), ["Cpu", "In1", "Out1"]);
});

test("devices filter by inhibited and search the catalog number", () => {
  assert.deepEqual(filterRows(rows, cols, "", { inhibited: "Inhibited" }).map((x) => x.name), ["In1"]);
  assert.deepEqual(filterRows(rows, cols, "L61", {}).map((x) => x.name), ["Cpu"]);
});

test("devices CSV names the spare cover and the lifecycle status in words", () => {
  const csv = toCsv(rows, cols).split("\r\n");
  assert.equal(csv[0], "Status,Catalog no.,Name,Series,Firmware,Slot,Address,Inhibited,Spares");
  assert.equal(csv[1], "End of life,1756-OB16E,Out1,,,3,,No,No spare");
});
