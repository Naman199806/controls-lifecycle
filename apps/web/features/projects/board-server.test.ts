import assert from "node:assert/strict";
import { test } from "node:test";
import { boardFromApi, itemBody, itemPatchBody } from "./board-map";
import { defaultBoard } from "./board-logic";

test("the server's board reads back with numeric positions and the project's title", () => {
  const b = boardFromApi({
    project_id: "p1", goal: "Cut changeover time", board: defaultBoard(),
    items: [{ id: "i1", project_id: "p1", ticket_id: null, title: "Order belts", status: "todo", owner_name: null, assignee_name: null, team: "", kind: "task", priority: "normal",
      line_id: null, machine_id: null, start_on: null, due_on: "2026-12-30", milestone_id: null, estimate_h: null, cost: null, custom: {}, position: "2.5" as unknown as number }],
    views: [], posts: [],
  }, "Line 2 shutdown");
  assert.equal(b.title, "Line 2 shutdown");
  assert.equal(b.items[0].position, 2.5);
  assert.equal(b.goal, "Cut changeover time");
});

test("only what the server takes is sent when adding or changing an item", () => {
  assert.deepEqual(itemBody({ title: "Order belts", due_on: "2026-12-30", priority: "high" }), { title: "Order belts", due_on: "2026-12-30", priority: "high" });
  const patch = itemPatchBody({ title: "Order 2 belts", status: "doing", position: 3, id: "x", project_id: "p", ticket_id: "t", cost: 40 });
  assert.deepEqual(patch, { title: "Order 2 belts", cost: 40 }); // status goes through /move; a ticket link and position are the server's
});
