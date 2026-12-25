import { test } from "node:test";
import assert from "node:assert/strict";
import { sampleLayout, sampleMachines } from "../line-map/mock";
import { sampleModelGlb } from "./sample-model";
import { blocks, cameraFor, EYE_M, fitModel, floorOf, modelYaw, focusPose, pixelRatio, projectPoint, tween, walkStep } from "./scene";
import { supportOf } from "./support";

test("blocks: footprints in metres, raised to their height; flat or missing heights get the kind's default", () => {
  const layout = sampleLayout(sampleMachines(2));
  const all = blocks(layout);
  const machine = all.find((b) => b.machineId === "sample-1")!;
  assert.equal(machine.height, 2.4);
  assert.deepEqual(machine.ring[0], [2, 2]);
  assert.deepEqual(machine.centre, [3.6, 3.4]);
  assert.deepEqual(machine.size, [3.2, 2.8]);
  assert.equal(all.find((b) => b.kind === "conveyor")!.height, 0.9);
  assert.equal(all.find((b) => b.kind === "wall")!.height, 3);
  assert.equal(all.find((b) => b.kind === "zone")!.height, 0.02);
  assert.ok(!all.some((b) => b.kind === "label"));
});

test("floor: the drawing's size in metres and its middle", () => {
  assert.deepEqual(floorOf({ width_mm: 30000, depth_mm: 12000 }), { width: 30, depth: 12, centre: [15, 6] });
});

test("cameras: orbit looks down from the front, top looks straight down, walk stands at eye height outside the line", () => {
  const floor = floorOf({ width_mm: 30000, depth_mm: 12000 });
  const orbit = cameraFor("orbit", floor, 2);
  assert.ok(orbit.position[1] > 5 && orbit.position[2] > floor.centre[1]);
  assert.deepEqual(orbit.target, [15, 0, 6]);
  const top = cameraFor("top", floor, 2);
  assert.ok(Math.abs(top.position[0] - 15) < 1e-6 && top.position[1] > 10 && Math.abs(top.position[2] - 6) < 0.1);
  const walk = cameraFor("walk", floor, 2);
  assert.equal(walk.position[1], EYE_M);
  assert.equal(walk.target[1], EYE_M);
  assert.ok(walk.position[2] > floor.depth);
  // A narrow screen stands further back, so the whole line still fits.
  assert.ok(cameraFor("orbit", floor, 0.5).position[1] > orbit.position[1]);
});

test("walk: up and down step along the view, left and right turn, eye height is kept; other keys do nothing", () => {
  const at = { position: [0, EYE_M, 10] as [number, number, number], target: [0, EYE_M, 0] as [number, number, number] };
  const forward = walkStep(at, "ArrowUp")!;
  assert.ok(forward.position[2] < 10 && forward.target[2] < 0);
  assert.equal(forward.position[1], EYE_M);
  assert.ok(walkStep(at, "ArrowDown")!.position[2] > 10);
  const right = walkStep(at, "ArrowRight")!;
  assert.deepEqual(right.position, at.position);
  assert.ok(right.target[0] > 0);
  assert.ok(walkStep(at, "ArrowLeft")!.target[0] < 0);
  assert.equal(walkStep(at, "a"), null);
});

test("models: scaled to fit the footprint and height without stretching, standing on the floor in its middle", () => {
  const fit = fitModel({ min: [-1, -1, -1], max: [1, 1, 1] }, { centre: [10, 4], size: [4, 2], height: 3 });
  assert.equal(fit.scale, 1);
  assert.deepEqual(fit.position, [10, 1, 4]);
  assert.equal(fitModel({ min: [0, 0, 0], max: [1000, 2000, 1000] }, { centre: [0, 0], size: [2, 2], height: 2 }).scale, 0.001);
  assert.equal(fitModel({ min: [0, 0, 0], max: [0, 0, 0] }, { centre: [0, 0], size: [2, 2], height: 2 }).scale, 1);
});

test("weak devices: no WebGL2 is none; a software renderer or very little memory is weak", () => {
  assert.equal(supportOf({ context: false }), "none");
  assert.equal(supportOf({ context: true, caveatContext: false }), "weak");
  assert.equal(supportOf({ context: true, caveatContext: true, memoryGb: 2 }), "weak");
  assert.equal(supportOf({ context: true, caveatContext: true, cores: 2 }), "weak");
  assert.equal(supportOf({ context: true, caveatContext: true, memoryGb: 8, cores: 8 }), "ok");
  assert.equal(supportOf({ context: true, caveatContext: true }), "ok");
});

test("sample model: a small, self-contained GLB with one mesh", () => {
  const glb = sampleModelGlb();
  const view = new DataView(glb);
  assert.equal(view.getUint32(0, true), 0x46546c67);
  assert.equal(view.getUint32(8, true), glb.byteLength);
  const json = JSON.parse(new TextDecoder().decode(new Uint8Array(glb, 20, view.getUint32(12, true))));
  assert.equal(json.meshes.length, 1);
  assert.ok(json.buffers[0].uri === undefined && glb.byteLength < 5000);
});

test("flights: the camera over an area, the way there, and where a point lands on the picture", () => {
  const all = blocks(sampleLayout(sampleMachines(20)));
  const part = all.filter((b) => b.machineId === "sample-1" || b.machineId === "sample-2");
  const pose = focusPose(part, 2);
  assert.deepEqual(pose.target.map((v) => Math.round(v * 10) / 10), [6.1, 0.8, 3.4]);
  assert.ok(pose.position[1] > 3 && pose.position[1] < cameraFor("orbit", floorOf(sampleLayout(sampleMachines(20))), 2).position[1]);
  const size = { width: 800, height: 400 };
  const middle = projectPoint(pose, size, pose.target);
  assert.ok(Math.abs(middle.x - 400) < 1e-6 && Math.abs(middle.y - 200) < 1e-6 && middle.inView);
  const right = projectPoint(pose, size, [pose.target[0] + 1, 0.8, pose.target[2]]);
  assert.ok(right.x > 400 && Math.abs(right.y - 200) < 1e-6);
  assert.ok(projectPoint(pose, size, [pose.target[0], 3, pose.target[2]]).y < 200);
  assert.equal(projectPoint(pose, size, [pose.position[0], pose.position[1], pose.position[2] + 5]).inView, false);
  const home = cameraFor("orbit", floorOf(sampleLayout(sampleMachines(20))), 2);
  assert.deepEqual(tween(home, pose, 0), home);
  assert.deepEqual(tween(home, pose, 1), pose);
});

test("pixel ratio: fewest pixels on a weak device, one each on a tablet or modest laptop, at most 1.5 otherwise", () => {
  assert.equal(pixelRatio({ dpr: 2, light: true }), 0.75);
  assert.equal(pixelRatio({ dpr: 2, light: false, touch: true }), 1);
  assert.equal(pixelRatio({ dpr: 2, light: false, memoryGb: 4 }), 1);
  assert.equal(pixelRatio({ dpr: 2, light: false, cores: 4 }), 1);
  assert.equal(pixelRatio({ dpr: 2, light: false, memoryGb: 8, cores: 8 }), 1.5);
  assert.equal(pixelRatio({ dpr: 0, light: false }), 1);
});

test("a model's turn adds to the machine's own rotation, clockwise seen from above like the drawing", () => {
  assert.equal(modelYaw(0, 0), 0);
  assert.equal(modelYaw(0, 90), -Math.PI / 2);
  assert.equal(modelYaw(90, 90), -Math.PI);
});
