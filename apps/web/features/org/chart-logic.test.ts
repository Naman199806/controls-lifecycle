import assert from "node:assert/strict";
import test from "node:test";
import {
  addDottedTo, chainOf, dropVerdict, layoutChart, movePlan, removeDottedFrom, searchPositions, subtreeCounts, UNDO_MS, undoOpen,
} from "./chart-logic";
import { sampleView } from "./fake";
import type { PositionView } from "./types";

const view = sampleView();
const P = view.positions;

function overlaps(boxes: { x: number; y: number; w: number; h: number }[]) {
  for (let i = 0; i < boxes.length; i++) for (let j = i + 1; j < boxes.length; j++) {
    const a = boxes[i], b = boxes[j];
    if (a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h) return [i, j];
  }
  return null;
}

function synthetic(n: number, fan = 12): PositionView[] {
  const out: PositionView[] = [];
  for (let i = 0; i < n; i++) {
    out.push({
      id: `s${i}`, user_id: `u${i}`, name: `Person ${i}`, email: null, joined: true, title: "Role", department_id: null, plant_id: null,
      level: "individual", reports_to_position_id: i === 0 ? null : `s${Math.floor((i - 1) / fan)}`, manager_name: null, dotted_lines: [], owns: [],
    });
  }
  return out;
}

test("the sample org lays out with no overlapping boxes and every box inside the canvas", () => {
  const l = layoutChart(P, new Set());
  assert.equal(l.nodes.size, P.length);
  const boxes = [...l.nodes.values()];
  assert.equal(overlaps(boxes), null);
  for (const b of boxes) assert.ok(b.x >= 0 && b.y >= 0 && b.x + b.w <= l.width && b.y + b.h <= l.height);
});

test("managers sit above their reports, centred over a single row of them", () => {
  const l = layoutChart(P, new Set());
  const boss = l.nodes.get("p-sam.reyes")!, kids = P.filter((p) => p.reports_to_position_id === "p-sam.reyes").map((p) => l.nodes.get(p.id)!);
  assert.ok(kids.length > 1);
  for (const k of kids) assert.ok(k.y > boss.y);
  const left = Math.min(...kids.map((k) => k.x)), right = Math.max(...kids.map((k) => k.x + k.w));
  assert.ok(Math.abs((left + right) / 2 - (boss.x + boss.w / 2)) < 1);
});

test("a manager with 12 reports wraps them into rows under the manager", () => {
  const l = layoutChart(synthetic(13), new Set());
  const kids = [...l.nodes].filter(([id]) => id !== "s0").map(([, b]) => b);
  assert.equal(kids.length, 12);
  assert.ok(new Set(kids.map((k) => k.y)).size >= 2, "more than one row");
  assert.ok(new Set(kids.map((k) => k.y)).size <= 3);
  assert.equal(overlaps([...l.nodes.values()]), null);
});

test("500 people lay out with no overlaps, in order, and the same way twice", () => {
  const people = synthetic(500, 7);
  const a = layoutChart(people, new Set()), b = layoutChart([...people].reverse(), new Set());
  assert.equal(overlaps([...a.nodes.values()]), null);
  for (const [id, box] of a.nodes) assert.deepEqual(b.nodes.get(id), box, `${id} is stable under input order`);
});

test("collapsing a branch hides everyone under it and keeps the count", () => {
  const open = layoutChart(P, new Set());
  const shut = layoutChart(P, new Set(["p-prod.akron"]));
  assert.ok(shut.nodes.has("p-prod.akron") && !shut.nodes.has("p-sup.filler") && !shut.nodes.has("p-op.one"));
  assert.ok(shut.nodes.size < open.nodes.size);
  const counts = subtreeCounts(P);
  assert.equal(counts.get("p-prod.akron"), 5);                          // two leads and three operators
  assert.equal(counts.get("p-op.one"), 0);
});

test("every connector starts at a manager's box and ends at the top of a report", () => {
  const l = layoutChart(P, new Set());
  assert.equal(l.edges.length, P.filter((p) => p.reports_to_position_id).length);
  const e = l.edges.find((x) => x.to === "p-sup.filler")!;
  const kid = l.nodes.get("p-sup.filler")!;
  assert.ok(e.path.startsWith("M") && /^M[\d. ]+/.test(e.path));
  assert.ok(e.path.endsWith(`${kid.x + kid.w / 2} ${kid.y}`));
  assert.ok(!e.path.includes("C") && !e.path.includes("Q"), "right angles only");
});

test("a branch that includes the viewer only is laid out from the visible top", () => {
  const sub = P.filter((p) => ["p-prod.akron", "p-sup.filler", "p-sup.pack", "p-op.one", "p-op.two", "p-op.three"].includes(p.id));
  const l = layoutChart(sub, new Set());
  assert.equal(l.nodes.size, 6);
  assert.equal(l.edges.length, 5);                                      // prod.akron's manager is not visible: it is a top
});

test("the move plan names who moves, from whom and to whom", () => {
  const plan = movePlan(P, "p-sup.filler", "p-sup.pack");
  assert.equal(plan.ok, true);
  assert.equal(plan.sentence, "Taylor Moss and 2 reports move from Chris Boyd to Casey Lund.");
  assert.deepEqual(plan.moving.map((m) => m.id).sort(), ["p-op.one", "p-op.two", "p-sup.filler"]);
  assert.deepEqual(plan.chain.map((c) => c.id), ["p-dana.ortiz", "p-sam.reyes", "p-prod.akron", "p-sup.pack"]);
});

test("the move plan reads right for one person, one report and the top", () => {
  assert.equal(movePlan(P, "p-op.three", "p-sup.filler").sentence, "Robin Sato moves from Casey Lund to Taylor Moss.");
  assert.equal(movePlan(P, "p-op.one", "p-sup.pack").sentence, "Alex Gray moves from Taylor Moss to Casey Lund.");
  assert.match(movePlan(P, "p-sup.filler", "p-prod.akron").sentence, /already reports/);
  assert.match(movePlan(P, "p-ci.lead", null).sentence, /to the top|move/i);
});

test("a drop on oneself or on one's own branch is refused with the cycle rule", () => {
  assert.equal(dropVerdict(P, "p-prod.akron", "p-prod.akron").ok, false);
  const under = dropVerdict(P, "p-prod.akron", "p-op.one");
  assert.equal(under.ok, false);
  assert.match(under.reason ?? "", /own branch|loop/i);
  assert.equal(movePlan(P, "p-prod.akron", "p-op.one").ok, false);
  assert.equal(dropVerdict(P, "p-prod.akron", "p-maint.akron").ok, true);
  assert.equal(dropVerdict(P, "p-prod.akron", "p-sam.reyes").ok, false, "already there is not a move");
});

test("dotted lines to a manager are added once and removed by their key", () => {
  const items = [{ kind: "line", target_id: "line-a1", label: "Filler line 1" }];
  const added = addDottedTo(items, { kind: "area", target_id: "position:p-lee.park" }, "Lee Park");
  assert.equal(added.length, 2);
  assert.deepEqual(added[1], { kind: "area", target_id: "position:p-lee.park", label: "Lee Park" });
  assert.equal(addDottedTo(added, { kind: "area", target_id: "position:p-lee.park" }, "Lee Park").length, 2);
  assert.deepEqual(removeDottedFrom(added, "area", "position:p-lee.park"), items);
});

test("search finds people by name, title or department and orders exact starts first", () => {
  const hits = searchPositions(P, view.departments, "tay");
  assert.equal(hits[0].id, "p-sup.filler");
  assert.ok(searchPositions(P, view.departments, "quality").length >= 3);
  assert.deepEqual(searchPositions(P, view.departments, "  "), []);
});

test("the chain runs from the top down to the selected person", () => {
  assert.deepEqual(chainOf(P, "p-op.one").map((p) => p.id), ["p-dana.ortiz", "p-sam.reyes", "p-prod.akron", "p-sup.filler", "p-op.one"]);
  assert.deepEqual(chainOf(P, "nobody"), []);
});

test("an undo is open for ten minutes and not a second longer", () => {
  const at = 1_000_000;
  assert.equal(undoOpen(at, at + UNDO_MS - 1), true);
  assert.equal(undoOpen(at, at + UNDO_MS + 1), false);
});
