import { test } from "node:test";
import assert from "node:assert/strict";
import { groupByMachine, UNGROUPED } from "./group-by-machine";
import type { Device, Match } from "@/lib/types";

const dev = (name: string, parent: string | null, is_controller = false) =>
  ({ name, parent, is_controller, catalog_number: name, raw_catalog_number: name }) as Device;
const m = (device_name: string, match_type: Match["match_type"]) => ({ device_name, match_type }) as Match;

test("walks the parent chain to the controller (self-parent root)", () => {
  const devices = [dev("Local", "Local", true), dev("ENET", "Local"), dev("VFD", "ENET")];
  const g = groupByMachine(devices);
  assert.equal(g.length, 1);
  assert.equal(g[0].machine, "Local");
  assert.deepEqual(g[0].devices.map((d) => d.name), ["Local", "ENET", "VFD"]);
});

test("separate controllers become separate machines; orphans and cycles go to Ungrouped", () => {
  const devices = [
    dev("PLC_A", null, true), dev("PLC_B", "PLC_B", true), dev("IO_A", "PLC_A"), dev("IO_B", "PLC_B"),
    dev("Lost", "Nowhere"), dev("X", "Y"), dev("Y", "X"),
  ];
  const g = groupByMachine(devices);
  assert.deepEqual(g.map((x) => x.machine), ["PLC_A", "PLC_B", UNGROUPED]);
  assert.deepEqual(g[2].devices.map((d) => d.name), ["Lost", "X", "Y"]);
});

test("counts spare coverage per machine; devices without a match are unknown", () => {
  const devices = [dev("Local", "Local", true), dev("A", "Local"), dev("B", "Local"), dev("C", "Local")];
  const g = groupByMachine(devices, [m("A", "exact"), m("B", "series_mismatch"), m("C", "no_spare")]);
  assert.deepEqual(g[0].coverage, { exact: 1, series_mismatch: 1, no_spare: 1, unknown: 1 });
});
