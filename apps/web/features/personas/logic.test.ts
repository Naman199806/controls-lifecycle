import { test } from "node:test";
import assert from "node:assert/strict";
import { defaultPersona, homeRedirect, isPersona, landingPath, myLineIds, resolveHomeLine } from "./logic";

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
  assert.equal(homeRedirect("engineer", "line-a1"), "/lines/line-a1");
  assert.equal(homeRedirect("maintenance", null), "/my-work");
  assert.equal(homeRedirect("maintenance", null, { tour: true }), null);
  assert.equal(homeRedirect(null, "line-a1"), null, "unknown persona (still loading): stay");
});
