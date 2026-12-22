import assert from "node:assert/strict";
import { test } from "node:test";
import { getMachineModels, type ModelSource } from "./api";
import { lodFor, withModel } from "./logic";

const rows = [
  { machine_id: "filler", lods: [1, 2, 3] },
  { machine_id: "capper", lods: [] },
  { machine_id: "labeler", lods: [1], turn_deg: 90 },
  { machine_id: "elsewhere", lods: [1, 2, 3] },
];

function source(asked: string[], fail = ""): ModelSource {
  return {
    list: async () => rows,
    glb: async (id, lod) => {
      asked.push(`${id}:${lod}`);
      if (id === fail) throw new Error("no file");
      return new ArrayBuffer(4);
    },
  };
}

test("only machines on the line with a converted model are fetched", () => {
  assert.deepEqual(withModel(rows, ["filler", "capper", "labeler"]).map((r) => r.machine_id), ["filler", "labeler"]);
  assert.equal(lodFor(8), 1);
  assert.equal(lodFor(9), 2);
});

test("GLB bytes come back by machine id, at a level the machine has", async () => {
  const asked: string[] = [];
  const got = await getMachineModels(["filler", "capper", "labeler"], source(asked));
  assert.deepEqual([...got.keys()].sort(), ["filler", "labeler"]);
  assert.deepEqual(asked.sort(), ["filler:1", "labeler:0"]);
  assert.deepEqual([got.get("filler")!.turnDeg, got.get("labeler")!.turnDeg], [0, 90]);
});

test("a file that cannot be read, or no list, leaves the box", async () => {
  assert.deepEqual([...(await getMachineModels(["filler", "labeler"], source([], "filler"))).keys()], ["labeler"]);
  const down: ModelSource = { list: async () => { throw new Error("offline"); }, glb: async () => new ArrayBuffer(0) };
  assert.equal((await getMachineModels(["filler"], down)).size, 0);
});

test("without an API there are none", async () => {
  assert.equal((await getMachineModels(["filler"])).size, 0);
});
