import assert from "node:assert/strict";
import test from "node:test";
import { FakeOrg, sampleView } from "./fake";
import { buildTree, canMove, directReports, health, parseCsv, validateCsv } from "./logic";

const view = sampleView();
const ctx = {
  departments: view.departments, plants: view.targets.plants, lines: view.targets.lines,
  projects: view.targets.projects, positions: view.positions,
};
const HEAD = "email,title,department,plant,manager_email,dotted_line\n";

test("the sample has one top, both plants, all eight departments and dotted lines", () => {
  const roots = buildTree(view.positions);
  assert.equal(roots.length, 1);
  assert.equal(new Set(view.positions.map((p) => p.department_id)).size, 8);
  assert.equal(new Set(view.positions.map((p) => p.plant_id).filter(Boolean)).size, 2);
  assert.ok(view.positions.filter((p) => p.dotted_lines.length).length >= 3);
});

test("a move under your own subtree is refused; a manager takes the subtree along", () => {
  assert.equal(canMove(view.positions, "p-sam.reyes", "p-op.one"), false);
  assert.equal(canMove(view.positions, "p-sam.reyes", "p-sam.reyes"), false);
  assert.equal(canMove(view.positions, "p-maint.akron", "p-prod.akron"), true);
});

test("visibility: subtree only, and a dotted-line owner gets no scorecard", () => {
  const o = new FakeOrg();
  assert.ok(o.canSee("u-maint.akron", "u-tech.one"));
  assert.ok(!o.canSee("u-maint.akron", "u-qual.akron"));
  assert.ok(!o.canSee("u-tech.one", "u-maint.akron"));
  assert.ok(!o.canSee("u-sup.filler", "u-tech.one"));
  assert.ok(o.canSee("u-dana.ortiz", "u-op.six"));
  assert.equal(o.managerOf("u-tech.one"), "u-maint.akron");
  assert.deepEqual(o.ownersOf("line", "line-a1"), ["u-sup.filler"]);
});

test("org health: a line with no owner, a vacant seat, and spans over 25", () => {
  const h = health(view.positions, view.targets.lines, view.targets.machines);
  assert.deepEqual(h.lines_without_owner.map((l) => l.id), ["line-d2"]);
  assert.equal(h.vacant_positions.length, 1);
  assert.equal(h.wide_spans.length, 0);
  const crowd = Array.from({ length: 26 }, (_, i) => ({ ...view.positions[1], id: `x${i}`, user_id: `ux${i}`, reports_to_position_id: "p-sam.reyes" }));
  assert.equal(health([...view.positions, ...crowd], [], []).wide_spans[0].user_id, "u-sam.reyes");
  assert.equal(directReports(view.positions).get("p-qual.akron"), 2); // the vacant seat is not a report
});

test("csv: quoted cells survive", () => {
  assert.deepEqual(parseCsv('a,b\r\n"x, y","say ""hi"""\r\n'), [["a", "b"], ["x, y", 'say "hi"']]);
});

test("csv preview: good rows pass, bad rows say why", () => {
  const good = validateCsv(`${HEAD}new@sample.example,Tech,maintenance,Akron,maint.akron@sample.example,line:Filler line 1\n`, ctx);
  assert.ok(good.ok);
  assert.equal(good.rows[0].action, "create");
  const bad = validateCsv(`${HEAD}a@sample.example,Tech,finance,Toledo,ghost@sample.example,line:Nope\n`, ctx);
  assert.ok(!bad.ok);
  assert.equal(bad.rows[0].errors.length, 4);
  assert.match(validateCsv("email,title\nx@y.example,T\n", ctx).file_errors[0], /department/);
});

test("csv preview: a loop with the existing chart is refused", () => {
  const p = validateCsv(`${HEAD}sam.reyes@sample.example,T,plant_leadership,Akron,maint.akron@sample.example,\n`, ctx);
  assert.match(p.rows[0].errors.join(" "), /loop/);
});
