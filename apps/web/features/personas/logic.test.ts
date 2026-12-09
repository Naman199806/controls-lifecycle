import { test } from "node:test";
import assert from "node:assert/strict";
import { defaultPersona, homeRedirect, isPersona, landingPath, myLineIds, resolveHomeLine } from "./logic";
import { needsLinePick, pickerGroups, pickerSkip } from "./logic";

test("persona defaults from the tenant role (same rule as store.personas)", () => {
  assert.equal(defaultPersona("owner"), "manager");
  assert.equal(defaultPersona("admin"), "manager");
  assert.equal(defaultPersona("member"), "engineer");
  assert.equal(defaultPersona("viewer"), "engineer");
  assert.equal(defaultPersona(null), "engineer");
  assert.ok(isPersona("maintenance") && !isPersona("operator") && !isPersona(null));
});

test("home line: chosen, else first owned, else first worked on", () => {
  const lines = [{ line_id: "a", role: "member" as const }, { line_id: "b", role: "owner" as const }];
  assert.equal(resolveHomeLine(null, lines), "b");
  assert.equal(resolveHomeLine("a", lines), "a");
  assert.equal(resolveHomeLine(null, [lines[0]]), "a");
  assert.equal(resolveHomeLine(null, []), null);
  assert.deepEqual(myLineIds([...lines, { line_id: "c", role: "owner" }]), ["b", "c", "a"]);
});

test("landing per persona", () => {
  assert.equal(landingPath("manager", "line-a1"), "/");
  assert.equal(landingPath("maintenance", "line-a1"), "/my-work");
  assert.equal(landingPath("engineer", "line a1"), "/lines/line%20a1");
  assert.equal(landingPath("engineer", null), "/");
});

test("what / does: scorecard and dashboard render, the rest redirect, never during the tour", () => {
  assert.equal(homeRedirect("manager", "line-a1"), null);
  assert.equal(homeRedirect("engineer", null), null);
  assert.equal(homeRedirect("engineer", "line-a1"), null, "engineers see their line cockpit at /");
  assert.equal(homeRedirect("maintenance", null), "/my-work");
  assert.equal(homeRedirect("maintenance", null, { tour: true }), null);
  assert.equal(homeRedirect(null, "line-a1"), null, "unknown persona (still loading): stay");
});


const L = (id: string, name: string, plant: string) => ({ id, name, plant });
const ALL = [L("b2", "Bottling 2", "Akron"), L("a1", "Assembly 1", "Akron"), L("c1", "Cases 1", "Dayton"), L("b1", "Bottling 1", "Akron")];

test("picker: My lines first (owned, then worked on), then All lines in each plant", () => {
  const g = pickerGroups(ALL, [{ line_id: "c1", role: "member" }, { line_id: "b2", role: "owner" }, { line_id: "gone", role: "owner" }]);
  assert.deepEqual(g.map((x) => [x.title, x.lines.map((l) => l.id)]), [
    ["My lines", ["b2", "c1"]],
    ["All lines in Akron", ["a1", "b1"]],
  ]);
  assert.deepEqual(pickerGroups(ALL, []).map((x) => x.title), ["Lines in Akron", "Lines in Dayton"]);
});

test("picker: one line skips it", () => {
  assert.equal(pickerSkip(["a1", "b1"], [{ line_id: "b1", role: "owner" }]), "b1");
  assert.equal(pickerSkip(["a1", "b1"], [{ line_id: "a1", role: "owner" }, { line_id: "b1", role: "member" }]), null);
  assert.equal(pickerSkip(["a1"], []), "a1");
  assert.equal(pickerSkip(["a1", "b1"], []), null);
  assert.equal(pickerSkip(["a1", "b1"], [{ line_id: "zz", role: "owner" }]), null, "a line I cannot see does not count");
});

test("first login asks engineers and maintenance to pick lines, never managers", () => {
  assert.equal(needsLinePick({ persona: "engineer", lines: [] }), true);
  assert.equal(needsLinePick({ persona: "maintenance", lines: [] }), true);
  assert.equal(needsLinePick({ persona: "manager", lines: [] }), false);
  assert.equal(needsLinePick({ persona: "engineer", lines: [{ line_id: "a", role: "owner" }] }), false);
  assert.equal(needsLinePick(null), false);
});
