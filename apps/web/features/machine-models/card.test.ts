import assert from "node:assert/strict";
import { test } from "node:test";
import { cardState, fileProblem, lineRows, MAX_MODEL_BYTES, nextTurn, sizeText } from "./card";
import { createMockModels } from "./mock";

const model = (over: object = {}) => ({
  machine_id: "m1", file_name: "SAMPLE.step", state: "ready" as const, error: null, lods: [{ lod: 0, bytes: 10, triangles: 1 }],
  size_mm: [3000, 2600, 2000], turn_deg: 0, built_at: "2026-12-01T00:00:00Z", ...over,
});

test("only STEP and IGES files up to the server's limit are sent", () => {
  for (const name of ["a.step", "a.STP", "a.iges", "a.igs"]) assert.equal(fileProblem({ name, size: 10 }), null);
  assert.match(fileProblem({ name: "a.stl", size: 10 })!, /STEP .* or IGES/);
  assert.match(fileProblem({ name: "a.step", size: MAX_MODEL_BYTES + 1 })!, /over 25 MB/);
  assert.match(fileProblem({ name: "a.step", size: 0 })!, /empty/);
});

test("the card says converting, ready or failed with the reason", () => {
  assert.equal(cardState(null).state, "none");
  assert.equal(cardState(model()).state, "ready");
  assert.deepEqual(cardState(model({ state: "queued", lods: [] })), { state: "converting", preview: false, reason: null });
  assert.deepEqual(cardState(model({ state: "queued" })), { state: "converting", preview: true, reason: null });
  assert.deepEqual(cardState(model({ state: "failed", error: "Too many faces.", lods: [] })),
    { state: "failed", preview: false, reason: "Too many faces." });
  // A job that died without recording why does not leave the card "converting" for ever.
  assert.equal(cardState(model({ state: "queued", lods: [] }), "failed").state, "failed");
  assert.match(cardState(model({ state: "queued" }), "failed").reason!, /Upload the file again/);
});

test("turning goes round in quarters", () => {
  assert.equal(nextTurn(0, 1), 90);
  assert.equal(nextTurn(270, 1), 0);
  assert.equal(nextTurn(0, -1), 270);
});

test("the size reads in metres: width, depth, height", () => {
  assert.equal(sizeText([3000, 2600, 2000]), "3.0 m wide, 2.0 m deep, 2.6 m high");
  assert.equal(sizeText(null), null);
});

test("the line's list: which machines have a model and which are still boxes", () => {
  const machines = [{ id: "m1", name: "Filler" }, { id: "m2", name: "Capper" }, { id: "m3", name: "Labeler" }, { id: "m4", name: "Packer" }];
  const rows = lineRows(machines, [model(), model({ machine_id: "m2", state: "queued", lods: [] }), model({ machine_id: "m3", state: "failed", lods: [] })]);
  assert.deepEqual(rows.map((r) => [r.name, r.drawn, r.note]), [
    ["Filler", "model", null], ["Capper", "box", "converting"], ["Labeler", "box", "failed"], ["Packer", "box", null],
  ]);
});

test("sample data: upload converts, a file that is not STEP fails with the reason, turn and remove work", async () => {
  let now = 0;
  const mock = createMockModels(() => now, () => new ArrayBuffer(8));
  assert.deepEqual((await mock.list()).map((m) => m.machine_id), ["mach-filler"]);

  await mock.upload("mach-capper", "SAMPLE.step", "ISO-10303-21;\n");
  const find = async (id: string) => (await mock.list()).find((m) => m.machine_id === id)!;
  assert.equal((await find("mach-capper")).state, "queued");
  now += 5000;
  assert.equal((await find("mach-capper")).state, "ready");

  await mock.upload("mach-capper", "SAMPLE_bad.step", "not a model");
  now += 5000;
  const bad = await find("mach-capper");
  assert.equal(bad.state, "failed");
  assert.match(bad.error!, /could not be read/);
  assert.equal(bad.lods.length, 1, "the earlier model is kept");

  await mock.turn("mach-capper", 90);
  assert.equal((await find("mach-capper")).turn_deg, 90);
  await mock.remove("mach-capper");
  assert.equal((await mock.list()).length, 1);
});

test("a tipped model's size is read the way it now stands", () => {
  const size = [1000, 2000, 3000];
  assert.equal(sizeText(size), "1.0 m wide, 3.0 m deep, 2.0 m high");
  assert.equal(sizeText(size, 90, 0), "1.0 m wide, 2.0 m deep, 3.0 m high");
  assert.equal(sizeText(size, 0, 270), "2.0 m wide, 3.0 m deep, 1.0 m high");
  assert.equal(sizeText(size, 90, 90), "2.0 m wide, 1.0 m deep, 3.0 m high");
  assert.equal(sizeText(size, 180, 180), sizeText(size));
});
