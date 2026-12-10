import { test } from "node:test";
import assert from "node:assert/strict";
import { orderTree, type TreeMachine } from "./equipment";

const m = (id: string, state: TreeMachine["state"], openStops = 0, criticality: number | null = null): TreeMachine => ({ id, name: id, state, stateLabel: "", openStops, criticality });

test("the machine tree puts what needs attention first", () => {
  const rows = [m("running-a", "running"), m("idle", "idle"), m("stopped-low", "stopped", 0, 1), m("stopped-crit", "stopped", 0, 5), m("unknown", "unknown", 2), m("running-b", "running", 1)];
  assert.deepEqual(orderTree(rows).map((r) => r.id), ["stopped-crit", "stopped-low", "idle", "unknown", "running-b", "running-a"]);
});
