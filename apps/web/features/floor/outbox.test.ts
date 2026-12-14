import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { drain, parseOutbox, resolveField, waitingLabel, type OutboxItem } from "./outbox";

const c = (id: string, at: string): OutboxItem => ({ id, at, kind: "comment", ticketId: "t1", text: id, photo: null });

describe("outbox", () => {
  it("labels the waiting count", () => {
    assert.equal(waitingLabel(3), "3 waiting to send");
    assert.equal(waitingLabel(0), "");
  });
  it("ignores a damaged store", () => {
    assert.deepEqual(parseOutbox("{nope"), []);
    assert.deepEqual(parseOutbox('[{"id":1},{"id":"a","at":"x","kind":"comment"}]').map((x) => x.id), ["a"]);
  });
  it("sends in the order made and clears what was sent", async () => {
    const seen: string[] = [];
    const r = await drain([c("b", "2026-01-01T10:02"), c("a", "2026-01-01T10:01")], (x) => { seen.push(x.id); });
    assert.deepEqual(seen, ["a", "b"]);
    assert.equal(r.left.length, 0);
    assert.equal(r.sent, 2);
  });
  it("keeps the failed item and the ones after it", async () => {
    const r = await drain([c("a", "1"), c("b", "2"), c("c", "3")], (x) => { if (x.id === "b") throw new Error("offline"); });
    assert.deepEqual(r.left.map((x) => x.id), ["b", "c"]);
    assert.equal(r.sent, 1);
  });
  it("applies the phone's value when nobody changed the field since", () => {
    const d = resolveField({ field: "priority", localValue: "urgent", localAt: "2026-01-01T10:00:00Z", current: "normal", remoteAt: "2026-01-01T09:00:00Z" });
    assert.equal(d.apply, true);
    assert.match(d.note, /from "normal" to "urgent"/);
  });
  it("keeps a newer edit and notes the phone's value (last write wins)", () => {
    const d = resolveField({ field: "title", localValue: "A", localAt: "2026-01-01T10:00:00Z", current: "B", remoteAt: "2026-01-01T10:05:00Z" });
    assert.equal(d.apply, false);
    assert.match(d.note, /not applied/);
    assert.match(d.note, /"A"/);
  });
  it("says nothing when the value already matches", () => {
    assert.deepEqual(resolveField({ field: "title", localValue: "A", localAt: "1", current: "A", remoteAt: null }), { apply: false, note: "" });
  });
});
