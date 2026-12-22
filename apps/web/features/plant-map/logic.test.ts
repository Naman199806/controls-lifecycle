import { test } from "node:test";
import assert from "node:assert/strict";
import { backgroundHref, choose, fitDrawing, lineSentence, mapState, oeeText, placesFor, proposedChoices } from "./logic";
import type { Outline, PlantMapLine } from "./types";

const line = (over: Partial<PlantMapLine> = {}): PlantMapLine => ({
  line_id: "l1", name: "Line 1", sample: true, footprint: null, drawing: null, oee: 0.8123, oee_band: "middle", marks: [], ...over,
});

test("a line says its state, OEE and why it is not compared; unknown is No data", () => {
  assert.equal(mapState("unknown"), "nodata");
  assert.equal(mapState(undefined), "nodata");
  assert.equal(oeeText(null, "none"), "OEE: none yet");
  assert.equal(oeeText(0.9, "high"), "OEE 90% (high)");
  assert.equal(lineSentence(line(), { line_id: "l1", state: "faulted", machines: 3, reporting: 3 }), "Line 1: Faulted, OEE 81%");
  assert.match(lineSentence(line({ marks: ["Stale data"] }), undefined), /No data, OEE 81%, not compared: Stale data/);
});

test("a layout is fitted inside its outline, keeping proportions, turned when the outline stands upright", () => {
  const drawing = { width_mm: 1000, depth_mm: 500, shapes: [{ kind: "machine", footprint: [[0, 0], [1000, 0], [1000, 500], [0, 500]] }] };
  const flat = fitDrawing({ x: 0, y: 0, w: 4000, h: 4000 }, drawing, 0);
  assert.deepEqual(flat[0].points, [[0, 1000], [4000, 1000], [4000, 3000], [0, 3000]]);
  const up = fitDrawing({ x: 0, y: 0, w: 2000, h: 4000 }, drawing, 0);
  const xs = up[0].points.map((p) => p[0]), ys = up[0].points.map((p) => p[1]);
  assert.deepEqual([Math.min(...xs), Math.max(...xs), Math.min(...ys), Math.max(...ys)], [0, 2000, 0, 4000]);
  assert.deepEqual(fitDrawing({ x: 0, y: 0, w: 0, h: 0 }, drawing), []);
});

test("only an svg becomes a background image", () => {
  assert.equal(backgroundHref(""), null);
  assert.equal(backgroundHref("<html>"), null);
  assert.match(backgroundHref('<svg stroke="currentColor"/>')!, /^data:image\/svg\+xml.*gray/);
});

test("a line is placed once: choosing it elsewhere frees the first outline", () => {
  const outlines = [{ key: "a", line_id: "l1", footprint: [[0, 0]] }, { key: "b", line_id: null, footprint: [[1, 1]] }] as unknown as Outline[];
  const start = proposedChoices(outlines);
  assert.deepEqual(start, { a: "l1", b: "" });
  const next = choose(start, "b", "l1");
  assert.deepEqual(next, { a: "", b: "l1" });
  assert.deepEqual(placesFor(outlines, next), [{ line_id: "l1", footprint: [[1, 1]] }]);
});
