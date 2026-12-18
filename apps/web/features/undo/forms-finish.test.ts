import { describe, it } from "node:test";
import assert from "node:assert/strict";
import { UndoQueue, UNDO_MS } from "./logic";

/** The Undo contract the reversible actions rely on (close and reopen a ticket, archive, unpin, mute): the reversal runs
 *  once on the server call it was given, a failure stays retryable, and after 10 seconds there is nothing to undo. */
describe("undo queue for reversible actions", () => {
  it("runs the reversal once and clears the toast", async () => {
    const q = new UndoQueue(() => 0);
    let calls = 0;
    const item = q.push("Archived Plant notes.", async () => { calls++; });
    assert.equal(await q.run(item.id), true);
    assert.equal(await q.run(item.id), false);
    assert.equal(calls, 1);
    assert.equal(q.items.length, 0);
  });
  it("keeps a failed reversal with the reason so it can be tried again", async () => {
    const q = new UndoQueue(() => 0);
    let fail = true;
    const item = q.push("Unpinned Home.", async () => { if (fail) throw new Error("Server said no."); });
    assert.equal(await q.run(item.id), false);
    assert.equal(q.items[0].failed, "Server said no.");
    fail = false;
    assert.equal(await q.run(item.id), true);
  });
  it("offers Undo for ten seconds and no longer", () => {
    let now = 0;
    const q = new UndoQueue(() => now);
    q.push("Closed #12.", async () => undefined);
    now = UNDO_MS - 1; q.expire(); assert.equal(q.items.length, 1);
    now = UNDO_MS; q.expire(); assert.equal(q.items.length, 0);
  });
});
