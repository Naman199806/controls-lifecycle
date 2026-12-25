import assert from "node:assert/strict";
import { test } from "node:test";
import { moveItems, turnItems } from "./arrange";
import { emptyDrawing, placeMachine, removeItem, resizeItem } from "./logic";
import { sayChange, sayCopy, sayPicked } from "./say";

let d = emptyDrawing();
d = placeMachine(d, "a", { id: "m1", name: "Filler" }, [2000, 2000]);
d = placeMachine(d, "b", { id: "m2", name: "Capper" }, [8000, 2000]);

test("what was picked", () => {
  assert.equal(sayPicked(d, []), "Nothing picked.");
  assert.equal(sayPicked(d, ["a"]), "Picked Filler.");
  assert.equal(sayPicked(d, ["a", "b"]), "Picked 2 items: Filler, Capper.");
});

test("where it moved and what it lines up with", () => {
  assert.equal(sayChange(d, moveItems(d, ["a"], 500, 0, 0), "m"), "Filler moved 0.5 m right. Top edge lines up with Capper. 3.5 m to Capper on the right.");
  assert.equal(sayChange(d, moveItems(d, ["a", "b"], -200, 1000, 0), "m"), "2 items moved 0.2 m left and 1 m down.");
});

test("sizes, turns, removals", () => {
  assert.equal(sayChange(d, resizeItem(d, "a", 3000, 2000), "m"), "Filler is now 3 m by 2 m.");
  assert.equal(sayChange(d, turnItems(d, ["a"], 90), "m"), "Filler turned to 90 degrees.");
  assert.equal(sayChange(d, removeItem(d, "a"), "m"), "Filler removed.");
  assert.equal(sayChange(d, d, "m"), "");
});

test("copying a machine says why not", () => {
  assert.equal(sayCopy(0, ["Filler"]), "A machine is on the floor once, so Filler was not copied. Copy works for walls, conveyors, zones and labels.");
  assert.equal(sayCopy(2, ["Filler", "Capper"]), "Copied 2 items. A machine is on the floor once, so 2 machines were not copied.");
  assert.equal(sayCopy(1, []), "Copied 1 item.");
});
