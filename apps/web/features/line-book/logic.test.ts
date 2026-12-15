import { test } from "node:test";
import assert from "node:assert/strict";
import {
  BookError, canDecide, checkMatrixEdit, contentText, diffContent, evaluate, publishState, reminderLevel, requiredTeams, resolveType, sameContent, snippet, validateContent,
} from "./logic";

const teams = [{ id: "t1", name: "Controls" }, { id: "t2", name: "Production" }, { id: "t3", name: "Quality" }];

test("controlled types default to the right teams and general ones need none", () => {
  const s = resolveType("settings", {}, teams);
  assert.equal(s.controlled, true);
  assert.deepEqual(requiredTeams(s, teams).map((t) => t.name), ["Controls", "Production", "Quality"]);
  assert.equal(resolveType("notes", {}, teams).controlled, false);
  assert.throws(() => resolveType("nope", {}, teams), BookError);
});

test("a plant override changes the teams, and unknown team ids are dropped", () => {
  const r = resolveType("settings", { settings: { team_ids: ["t1", "gone"] } }, teams);
  assert.deepEqual(r.team_ids, ["t1"]);
});

test("controlled to general needs approval, general to controlled is direct", () => {
  assert.throws(() => checkMatrixEdit(false, true), BookError);
  assert.doesNotThrow(() => checkMatrixEdit(true, false));
});

test("every required team must approve; any reject or change request stops it", () => {
  const req = teams;
  assert.equal(evaluate(req, []).state, "pending");
  assert.equal(evaluate(req, [{ team_id: "t1", decision: "approve" }, { team_id: "t2", decision: "approve" }]).state, "pending");
  assert.equal(evaluate(req, req.map((t) => ({ team_id: t.id, decision: "approve" as const }))).state, "approved");
  assert.equal(evaluate(req, [{ team_id: "t1", decision: "approve" }, { team_id: "t3", decision: "reject", comment: "no" }]).state, "rejected");
  assert.equal(evaluate(req, [{ team_id: "t2", decision: "changes", comment: "x" }]).state, "changes");
  assert.equal(evaluate([], []).state, "unrouted");
  assert.deepEqual(evaluate(req, [{ team_id: "t1", decision: "approve" }]).pending, ["Production", "Quality"]);
});

test("the requester never decides; an admin decides only for an empty team", () => {
  assert.ok(canDecide({ userId: "a", requesterId: "a", onTeam: true, teamHasPeople: true, isAdmin: true }));
  assert.equal(canDecide({ userId: "b", requesterId: "a", onTeam: true, teamHasPeople: true, isAdmin: false }), null);
  assert.ok(canDecide({ userId: "b", requesterId: "a", onTeam: false, teamHasPeople: true, isAdmin: true }));
  assert.equal(canDecide({ userId: "b", requesterId: "a", onTeam: false, teamHasPeople: false, isAdmin: true }), null);
});

test("an effective date in the future waits, today or none publishes", () => {
  assert.equal(publishState(null, "2026-05-01"), "publish");
  assert.equal(publishState("2026-05-01", "2026-05-01"), "publish");
  assert.equal(publishState("2026-05-02", "2026-05-01"), "wait");
});

test("reminders after a day, escalation after three", () => {
  const now = Date.now();
  assert.equal(reminderLevel(new Date(now - 3600_000).toISOString(), now), "none");
  assert.equal(reminderLevel(new Date(now - 25 * 3600_000).toISOString(), now), "remind");
  assert.equal(reminderLevel(new Date(now - 73 * 3600_000).toISOString(), now), "escalate");
  assert.equal(reminderLevel(null, now), "none");
});

const table = (v: string) => ({
  columns: [{ key: "name", label: "Setpoint", unit: "" }, { key: "value", label: "Value", unit: "ml" }],
  rows: [{ id: "r1", cells: { name: "Fill", value: v } }, { id: "r2", cells: { name: "Cap", value: "12" } }],
});

test("a table diff marks only the changed cell", () => {
  const d = diffContent("table", table("502"), table("505"));
  assert.equal(d.changed, true);
  const row = d.rows.find((r) => r.id === "r1")!;
  assert.equal(row.status, "changed");
  assert.equal(row.cells.value.changed, true);
  assert.equal(row.cells.name.changed, false);
  assert.equal(d.rows.find((r) => r.id === "r2")!.status, "same");
  assert.equal(diffContent("table", table("1"), table("1")).changed, false);
});

test("a text diff shows added and removed lines", () => {
  const d = diffContent("rich_text", { text: "a\nb" }, { text: "a\nc" });
  assert.deepEqual(d.lines.filter((l) => l.op !== "same").map((l) => `${l.op}:${l.text}`).sort(), ["add:c", "del:b"]);
});

test("content is validated and cannot be oversized", () => {
  assert.deepEqual(validateContent("rich_text", { text: "hi" }), { text: "hi" });
  assert.throws(() => validateContent("rich_text", { text: "x".repeat(20001) }), BookError);
  assert.throws(() => validateContent("table", { columns: [], rows: [] } as never), BookError);
});

test("search text and snippets find words inside sections", () => {
  const t = contentText("table", table("502"));
  assert.match(t, /Fill/);
  assert.match(snippet("The quick brown fox jumps over the lazy dog".repeat(5), "lazy"), /lazy/);
  assert.equal(sameContent({ a: 1, b: 2 }, { b: 2, a: 1 }), true);
});
