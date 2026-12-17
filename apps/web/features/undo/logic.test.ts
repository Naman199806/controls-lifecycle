import assert from "node:assert/strict";
import { test } from "node:test";
import { UNDO_MS, UndoQueue } from "./logic";

test("undo calls the reversal and removes the toast", async () => {
  let reopened = 0;
  const q = new UndoQueue(() => 0);
  const it = q.push("Ticket closed", async () => { reopened++; });
  assert.equal(await q.run(it.id), true);
  assert.equal(reopened, 1);
  assert.equal(q.items.length, 0);
});
test("toast expires after 10 seconds", () => {
  let t = 0; const q = new UndoQueue(() => t);
  q.push("x", async () => {});
  t = UNDO_MS - 1; q.expire(); assert.equal(q.items.length, 1);
  t = UNDO_MS; q.expire(); assert.equal(q.items.length, 0);
});
test("a failed undo stays with its reason", async () => {
  const q = new UndoQueue(() => 0);
  const it = q.push("x", async () => { throw new Error("Server said no"); });
  assert.equal(await q.run(it.id), false);
  assert.equal(q.items[0].failed, "Server said no");
});
