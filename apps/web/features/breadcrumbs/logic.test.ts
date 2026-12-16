/** Brief 231: company › plant › department › line › machine, at each depth. */
import assert from "node:assert/strict";
import { test } from "node:test";
import { routeContext, siblingHref } from "../../components/shell/context";
import { buildCrumbs, departmentsOf, lineDepartment, type CrumbInput } from "./logic";

const plant = { id: "p1", name: "Akron" };
const department = { id: "d1", name: "Production" };
const line = { id: "l1", name: "Filler" };
const machine = { id: "m1", name: "Capper" };
const trail = (i: Omit<CrumbInput, "company">, can: (k: string) => boolean = () => true) =>
  buildCrumbs({ company: "Acme", ...i }, can).map((c) => [c.level, c.label, c.href, c.current]);

test("each depth ends on the deepest level", () => {
  assert.deepEqual(trail({}), [["company", "Acme", "/company", true]]);
  assert.deepEqual(trail({ plant }), [["company", "Acme", "/company", false], ["plant", "Akron", "/plants/p1", true]]);
  assert.deepEqual(trail({ plant, department }).at(-1), ["department", "Production", "/departments/d1", true]);
  assert.deepEqual(trail({ plant, department, line }).map((c) => c[0]), ["company", "plant", "department", "line"]);
  assert.deepEqual(trail({ plant, department, line, machine }).at(-1), ["machine", "Capper", "/machines/m1", true]);
  assert.deepEqual(trail({ plant, line }).map((c) => c[0]), ["company", "plant", "line"], "no department known: skipped");
});

test("a tab below the hub takes the current mark", () => {
  const t = trail({ plant, line, tab: "PM plan" });
  assert.deepEqual(t.at(-1), ["tab", "PM plan", null, true]);
  assert.equal(t.at(-2)![3], false);
});

test("a level you can't open is plain text", () => {
  const t = trail({ plant, department, line, machine }, (k) => k !== "company" && k !== "plant");
  assert.deepEqual(t.map((c) => c[2]), [null, null, "/departments/d1", "/lines/l1", "/machines/m1"]);
});

test("departments of a plant, and the one that owns its lines", () => {
  const d = (id: string, key: string, plant_id: string | null, hidden = false) => ({ id, key, name: key, plant_id, hidden, scope: plant_id ? "plant" as const : "company" as const });
  const deps = [d("a", "production", null), d("b", "production", "p2"), d("c", "quality", "p1"), d("e", "npi", null, true)];
  assert.deepEqual(departmentsOf(deps, "p1").map((x) => x.id), ["a", "c"]);
  assert.equal(lineDepartment(deps, "p1")?.id, "a");
  assert.equal(lineDepartment(deps, "p2")?.id, "b", "the plant's own wins");
  assert.equal(lineDepartment([], "p1"), null);
});

test("department and plant addresses have a context; switching keeps the section", () => {
  assert.deepEqual(routeContext("/departments/d1"), { kind: "department", id: "d1" });
  assert.deepEqual(routeContext("/departments/quality/work"), { kind: "department", id: "quality" });
  assert.deepEqual(routeContext("/plant/p1"), { kind: "plant", id: "p1" });
  assert.equal(routeContext("/departments"), null);
  assert.equal(siblingHref("/departments/d1/work", "department", "d1", "d2"), "/departments/d2/work");
});
