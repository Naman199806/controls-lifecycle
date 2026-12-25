import assert from "node:assert/strict";
import { test } from "node:test";
import { copyLayout, matchMachines } from "./copy-line";
import { addLink, emptyDrawing } from "./logic";
import { addPart, placeSized, type MachineSize } from "./sizes";

const ids = (() => { let n = 0; return () => `00000000-0000-4000-8000-${String(++n).padStart(12, "0")}`; })();
const size = (w: number, source: MachineSize["source"] = "data_sheet"): MachineSize =>
  ({ machine_id: "", name: "", model: "", shape: "block", width_mm: w, depth_mm: 1000, height_mm: 2000, source, note: "", clear_mm: null });

test("machines match by name, with line numbers set aside only when that leaves no doubt", () => {
  const from = [{ id: "a", name: "Filler 1" }, { id: "b", name: "Capper" }, { id: "c", name: "Wrapper" }, { id: "d", name: "Robot 1" }, { id: "e", name: "Robot 2" }];
  const to = [{ id: "x", name: "filler 2" }, { id: "y", name: "  CAPPER " }, { id: "z", name: "Palletizer" }, { id: "w", name: "Robot 3" }];
  assert.deepEqual(matchMachines(from, to), { a: "x", b: "y", c: "", d: "", e: "" });
});

test("copying a sister line: matched machines, floor parts and their links; the rest is left for a person", () => {
  let source = placeSized(emptyDrawing(20_000, 8000), ids(), { id: "a", name: "Filler 1" }, [1000, 1000], size(2500));
  source = placeSized(source, ids(), { id: "b", name: "Capper" }, [5000, 1000], size(1500, "guess"));
  source = placeSized(source, ids(), { id: "c", name: "Wrapper" }, [9000, 1000], size(2000));
  source = addPart(source, ids(), "column", [100, 5000]);
  source = addLink(source, ids(), source.items[0].id, source.items[1].id);
  source = addLink(source, ids(), source.items[1].id, source.items[2].id);
  const mine = { ...emptyDrawing(), background: { document_id: "doc", x_mm: 0, y_mm: 0, rotation_deg: 0, mm_per_unit: 1 } };
  const target = [{ id: "x", name: "Filler 2", model: "SampleCo F1" }, { id: "y", name: "Capper", model: "" }, { id: "z", name: "Case packer", model: "" }];
  const out = copyLayout(mine, source, { a: "x", b: "y", c: "" }, target, { line: "Line 1", models: new Map([["a", "SampleCo F1"]]), newId: ids });
  assert.deepEqual(out.items.map((i) => [i.label, i.machine_id, i.size_source ?? null]),
    [["Filler 2", "x", "same_model"], ["Capper", "y", "guess"], ["Column 1", null, null]]);
  assert.match(out.items[1].size_note!, /Line 1/);
  assert.equal(out.links.length, 1);
  assert.equal(out.width_mm, 20_000);
  assert.equal(out.background?.document_id, "doc", "this line keeps its own floor plan");
  assert.ok(out.items.every((i) => !source.items.some((s) => s.id === i.id)));
});
