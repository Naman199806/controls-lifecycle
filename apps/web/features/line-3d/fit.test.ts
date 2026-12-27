import { test } from "node:test";
import assert from "node:assert/strict";
import { placeLabels } from "../line-map/focus";
import { sampleLayout, sampleMachines } from "../line-map/mock";
import { fitLine, fitPoints, fitPose, LABEL_PAD, topOfBlock } from "./fit";
import { blocks, projectPoint, type Pose } from "./scene";

/** The part of the frame the machines cover once the camera is fitted, as shares of the room left beside the labels. */
function covered(pose: Pose, points: ReturnType<typeof fitPoints>, size: { width: number; height: number }) {
  const at = points.map((p) => projectPoint(pose, size, p));
  const xs = at.map((p) => p.x), ys = at.map((p) => p.y);
  const pad = LABEL_PAD(size.width);
  return {
    wide: (Math.max(...xs) - Math.min(...xs)) / (size.width - 2 * pad.side),
    tall: (Math.max(...ys) - Math.min(...ys)) / (size.height - pad.top - pad.bottom),
    left: Math.min(...xs), right: size.width - Math.max(...xs), top: Math.min(...ys), bottom: size.height - Math.max(...ys),
  };
}

const line = blocks(sampleLayout(sampleMachines(12)));

for (const [name, width, maxHeight] of [["a 1440 screen", 830, 630], ["a phone", 358, 590]] as const) {
  test(`a 12-machine line fills the picture on ${name}, with room for the labels`, () => {
    const points = fitPoints(line);
    const got = fitLine(line, width, maxHeight, "orbit");
    assert.ok(got.height <= maxHeight && got.height >= 260, `${got.height}`);
    const c = covered(got.pose, points, { width, height: got.height });
    assert.ok(Math.max(c.wide, c.tall) > 0.97, "the line reaches the edge of the room left for it");
    assert.ok(c.wide > 0.9 || c.tall > 0.9);
    const pad = LABEL_PAD(width);
    assert.ok(c.top >= pad.top - 1 && c.left >= pad.side - 1 && c.right >= pad.side - 1 && c.bottom >= pad.bottom - 1, JSON.stringify(c));
  });
}

test("a long line runs down a phone and across a wide screen; the frame is as tall as the line needs", () => {
  const long = blocks(sampleLayout(sampleMachines(10)));
  const wide = fitLine(long, 900, 700, "orbit");
  assert.equal(wide.yawDeg, 0);
  assert.ok(wide.height < 500, `a thin line does not get a tall frame: ${wide.height}`);
  const phone = fitLine(long, 358, 590, "orbit");
  assert.equal(phone.yawDeg, 90);
  assert.ok(phone.height > 450, `${phone.height}`);
});

test("the top view fits too, and an empty drawing does not break", () => {
  const got = fitLine(line, 830, 630, "top");
  assert.ok(got.pose.position[1] > 5);
  assert.ok(Math.abs(got.pose.position[2] - got.pose.target[2]) < 0.2 || got.yawDeg === 90);
  const none = fitLine([], 400, 500, "orbit");
  assert.ok(Number.isFinite(none.pose.position[0]) && none.height >= 260);
  assert.ok(Number.isFinite(fitPose([[0, 0, 0]], { width: 400, height: 300 }, { yawDeg: 0, pitchDeg: 40 }).position[1]));
});

test("a label's hook is the highest point of its machine on screen, so a label above it covers none of it", () => {
  const got = fitLine(line, 830, 630, "orbit");
  const size = { width: 830, height: got.height };
  const block = line.find((b) => b.machineId === "sample-3")!;
  const hook = topOfBlock(block, (p) => projectPoint(got.pose, size, p));
  for (const [x, z] of block.ring) for (const y of [0, block.height]) assert.ok(projectPoint(got.pose, size, [x, y, z]).y >= hook.y - 0.01);
});

test("where there is room above, a label is moved up and never down onto its machine", () => {
  const frame = { width: 400, height: 400 };
  const item = (key: string, priority: number) => ({ key, x: 200, y: 300, w: 100, h: 40, priority });
  const placed = placeLabels([item("a", 0), item("b", 1), item("c", 2)], frame, [], [0, -1, -2, -3, 1]);
  assert.deepEqual([placed.get("a")!.top, placed.get("b")!.top, placed.get("c")!.top], [260, 217, 174]);
});
