import { test } from "node:test";
import assert from "node:assert/strict";
import { addChild, canAddChild, pathOf, rename, retire, rows, sameNodes, setBigLoss } from "./logic";
import type { NodeIn } from "./types";

const base: NodeIn[] = [
  { id: "a", parent_id: null, name: "Minor stop", big_loss: null, retired_into: null },
  { id: "b", parent_id: "a", name: "Infeed", big_loss: null, retired_into: null },
  { id: "c", parent_id: "b", name: "Jam at infeed", big_loss: "minor_stops", retired_into: null },
];

test("lists reasons in tree order with depth and leaf", () => {
  assert.deepEqual(rows(base).map((r) => [r.name, r.depth, r.leaf]), [["Minor stop", 1, false], ["Infeed", 2, false], ["Jam at infeed", 3, true]]);
});

test("stops at three levels", () => {
  assert.equal(canAddChild(rows(base), "b"), true);
  assert.equal(canAddChild(rows(base), "c"), false);
});

test("a parent hands its big loss to the new leaf and keeps none itself", () => {
  const leaf: NodeIn[] = [{ id: "x", parent_id: null, name: "Setup", big_loss: "setup_changeover", retired_into: null }];
  const next = addChild(leaf, "x", " Cleaning ", null, "y");
  assert.equal(next.find((n) => n.id === "x")?.big_loss, null);
  const y = next.find((n) => n.id === "y");
  assert.deepEqual([y?.name, y?.big_loss, y?.parent_id], ["Cleaning", "setup_changeover", "x"]);
});

test("rename keeps the id, retire points at another reason, paths read top to bottom", () => {
  const renamed = rename(base, "c", "Infeed jam");
  assert.equal(renamed.find((n) => n.id === "c")?.id, "c");
  assert.equal(pathOf(renamed, "c"), "Minor stop › Infeed › Infeed jam");
  assert.equal(retire(base, "c", "z").find((n) => n.id === "c")?.retired_into, "z");
  assert.equal(setBigLoss(base, "c", "speed_loss").find((n) => n.id === "c")?.big_loss, "speed_loss");
  assert.equal(sameNodes(base, [...base].reverse()), true);
  assert.equal(sameNodes(base, renamed), false);
});
