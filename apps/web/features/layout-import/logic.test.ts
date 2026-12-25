import { emptyDrawing } from "../layout-editor/logic";
import assert from "node:assert/strict";
import test from "node:test";
import { ApiError } from "../../lib/api/client";
import {
  chooseMachine, confirmBody, draftFrom, explain, fileProblem, initialChoices, untickedKeys, loadPending, planHref, savePending, scaleBetween, svgSize,
  underlayBox, keepLinks, underPicture } from "./logic";
import type { PreviewItem } from "./types";

const item = (key: string, extra: Partial<PreviewItem> = {}): PreviewItem => ({
  key, kind: "machine", layer: "MACHINES", block: null, name: key, footprint_mm: [[0, 0], [100, 0], [100, 200]], path_mm: null,
  rotation_deg: 90, height_mm: 2000, z_order: 0, suggested: true, machine_id: null, machine_name: null, match: null, score: 0, ...extra,
});

test("files that cannot be read are refused in plain words before they are sent", () => {
  assert.match(fileProblem("plan.DWG", 10)!, /DXF/);
  assert.match(fileProblem("plan.dwg", 10)!, /Save As/);
  assert.match(fileProblem("plan.pdf", 10)!, /not a DXF/);
  assert.match(fileProblem("plan.dxf", 21 * 1024 * 1024)!, /too large/);
  assert.equal(fileProblem("Plan.DXF", 1000), null);
});

test("the server's refusals keep their reason and say what to do", () => {
  assert.match(explain(new ApiError("X", "drawings above 200000 entities are not read", 413, null))!, /too large.*200000/);
  assert.match(explain(new ApiError("X", "not a readable ASCII DXF file", 422, null))!, /could not be read.*ASCII DXF/);
  assert.equal(explain(new ApiError("X", "boom", 500, null)), null);
  assert.equal(explain(new Error("x")), null);
});

test("choices start from the reader's proposals, and a machine is placed once", () => {
  const items = [item("a", { machine_id: "m1" }), item("b"), item("c", { suggested: false })];
  const start = initialChoices(items);
  assert.deepEqual(start.a, { use: true, machine: "m1" });
  assert.equal(start.c.use, false);
  const moved = chooseMachine(start, "b", "m1");
  assert.deepEqual([moved.a.machine, moved.b.machine], ["", "m1"]);
  assert.equal(chooseMachine(start, "c", "m2").c.use, true);
});

test("two points and the real distance set the scale", () => {
  assert.equal(scaleBetween([0, 0], [300, 400], 1000), 2);
  assert.equal(scaleBetween([0, 0], [0, 0], 1000), null);
  assert.equal(scaleBetween([0, 0], [10, 0], 0), null);
  assert.equal(scaleBetween([0, 0], [10, 0], NaN), null);
});

test("what is confirmed is scaled, and the draft carries the drawing behind it", () => {
  const items = [item("a", { machine_id: "m1" }), item("b")];
  const body = confirmBody({ width_mm: 1000, height_mm: 500 }, items, { a: { use: true, machine: "m1" }, b: { use: false, machine: "" } }, 2);
  assert.deepEqual([body.width_mm, body.height_mm, body.items.length], [2000, 1000, 1]);
  assert.deepEqual(body.items[0].footprint_mm, [[0, 0], [200, 0], [200, 400]]);
  assert.equal(body.items[0].machine_id, "m1");
  const drawing = draftFrom({ units: "mm", width_mm: 2000, depth_mm: 1000, items: [] }, "doc-1", 2, "plan.dxf");
  assert.deepEqual(drawing.background, { document_id: "doc-1", x_mm: 0, y_mm: 0, rotation_deg: 0, mm_per_unit: 2 });
  assert.match(drawing.note, /plan\.dxf/);
  assert.equal(draftFrom({ units: "mm", width_mm: 1, depth_mm: 1, items: [] }, null, 1, "x".repeat(400)).background, null);
  assert.ok(draftFrom({ units: "mm", width_mm: 1, depth_mm: 1, items: [] }, null, 1, "x".repeat(400)).note.length <= 300);
});

test("the background lies where its version says, at its scale", () => {
  const svg = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 50"></svg>';
  assert.deepEqual(svgSize(svg), [100, 50]);
  assert.equal(svgSize("<svg>"), null);
  assert.deepEqual(underlayBox(svg, { document_id: "d", x_mm: 5, y_mm: 6, rotation_deg: 0, mm_per_unit: 3 }), { x: 5, y: 6, width: 300, height: 150, rotation: 0 });
});

test("a drawing being read in the background is remembered per line", () => {
  const kept = new Map<string, string>();
  const store = { getItem: (k: string) => kept.get(k) ?? null, setItem: (k: string, v: string) => void kept.set(k, v), removeItem: (k: string) => void kept.delete(k) };
  savePending("line-1", { jobId: "j", fileName: "p.dxf" }, store);
  assert.deepEqual(loadPending("line-1", store), { jobId: "j", fileName: "p.dxf" });
  assert.equal(loadPending("line-2", store), null);
  savePending("line-1", null, store);
  assert.equal(loadPending("line-1", store), null);
  store.setItem("cl.layout-import.line-1", "not json");
  assert.equal(loadPending("line-1", store), null);
});

test("the drawing's lines are wide enough to see in an image", () => {
  const href = planHref('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 25000 9000"><path d="M0 0 1 1"/></svg>')!;
  assert.match(decodeURIComponent(href), /stroke-width:36px!important.*stroke-width:72px!important.*<\/svg>$/);
  assert.equal(planHref("<p>"), null);
});

test("footprints not put on the layout are named so the drawing behind keeps them", () => {
  const items = [{ key: "item-1" }, { key: "item-2" }, { key: "item-3" }];
  assert.deepEqual(untickedKeys(items, { "item-1": { use: true, machine: "" }, "item-2": { use: false, machine: "" } }), ["item-2", "item-3"]);
});

test("a floor plan over a draft keeps which machine feeds which, through the conveyors between (brief 343)", () => {
  const item = (id: string, machine_id: string | null) => ({ id, machine_id, kind: (machine_id ? "machine" : "conveyor") as "machine" | "conveyor",
    label: id, footprint: [[0, 0], [1, 0], [1, 1]] as [number, number][], height_mm: 0, rotation_deg: 0, z: 0 });
  const link = (from_item: string, to_item: string, buffer_units: number | null = null) =>
    ({ id: `${from_item}-${to_item}`, from_item, to_item, kind: "product" as const, buffer_units, path: [] });
  const draft = { ...emptyDrawing(), items: [item("a", "A"), item("belt", null), item("b", "B"), item("c", "C")],
    links: [link("a", "belt", 40), link("belt", "b"), link("b", "c")] };
  const plan = { ...emptyDrawing(), items: [item("x", "A"), item("y", "B")], links: [] };
  let n = 0;
  const kept = keepLinks(plan, draft, () => `new-${++n}`);
  assert.deepEqual(kept.links, [{ id: "new-1", from_item: "x", to_item: "y", kind: "product", buffer_units: 40, path: [] }]);
  assert.deepEqual(keepLinks(kept, draft, () => "again").links, kept.links);
});

test("a picture is put under the drawing at its known scale, and the floor grows to hold it (brief 343)", () => {
  const d = underPicture(emptyDrawing(30_000, 12_000), "doc", [1000, 800], 40);
  assert.deepEqual(d.background, { document_id: "doc", x_mm: 0, y_mm: 0, rotation_deg: 0, mm_per_unit: 40 });
  assert.deepEqual([d.width_mm, d.depth_mm], [40_000, 32_000]);
  assert.deepEqual([underPicture(d, "doc", [10, 10], 1).width_mm, underPicture(d, "doc", [1_000_000, 10], 1000).width_mm], [40_000, 10_000_000]);
});

test("walls and columns from a floor plan come locked; the rest do not", () => {
  const read = (kind: string, label: string) => ({ id: label, kind, machine_id: null, label, footprint: [[0, 0], [1, 0], [1, 1]], height_mm: 0, rotation_deg: 0, z: 0 });
  const d = draftFrom({ units: "mm", width_mm: 1, depth_mm: 1, items: [read("wall", "w"), read("zone", "Column C3"), read("zone", "Area"), { ...read("machine", "Column press"), machine_id: "m" }] } as never, null, 1, "p.dxf");
  assert.deepEqual(d.items.map((i) => i.locked), [true, true, false, false]);
});
