import assert from "node:assert/strict";
import { test } from "node:test";
import { createSaver, type SaveState } from "./saver";

function setup(save: (v: string) => Promise<number>, delay = 1000) {
  const states: SaveState[] = [];
  let pending: (() => void) | null = null;
  const saver = createSaver<string, number>({
    save, delay, onState: (s) => states.push(s), onSaved: () => {},
    schedule: (fn) => { pending = fn; return () => { if (pending === fn) pending = null; }; },
  });
  return { saver, states, tick: () => { const f = pending; pending = null; f?.(); }, waiting: () => pending !== null };
}

test("changes are saved once, after the pause, with the latest drawing", async () => {
  const sent: string[] = [];
  const s = setup(async (v) => { sent.push(v); return sent.length; });
  s.saver.change("a");
  s.saver.change("b");
  assert.equal(s.saver.dirty(), true);
  s.tick();
  assert.equal(await s.saver.flush(), 1);
  assert.deepEqual(sent, ["b"]);
  assert.equal(s.saver.dirty(), false);
  assert.deepEqual(s.states.map((x) => x.kind), ["unsaved", "unsaved", "saving", "saved"]);
});

test("a change made while saving is saved after, one request at a time", async () => {
  const sent: string[] = [];
  let release = () => {};
  const s = setup((v) => new Promise<number>((res) => { sent.push(v); release = () => res(sent.length); }));
  s.saver.change("a");
  const first = s.saver.flush();
  await Promise.resolve();
  s.saver.change("b");
  s.tick();
  assert.deepEqual(sent, ["a"]);
  release();
  await new Promise((r) => setImmediate(r));
  assert.deepEqual(sent, ["a", "b"]);
  release();
  assert.equal(await first, 2);
});

test("a failed save stays dirty, says why, and the next flush sends it again", async () => {
  let fail = true;
  const s = setup(async () => { if (fail) throw new Error("offline"); return 7; });
  s.saver.change("a");
  await assert.rejects(s.saver.flush(), /offline/);
  assert.equal(s.saver.dirty(), true);
  assert.equal(s.states.at(-1)?.kind, "failed");
  fail = false;
  assert.equal(await s.saver.flush(), 7);
});

test("nothing to save: flush answers with the last result, and reset forgets the pending change", async () => {
  const s = setup(async () => 1);
  assert.equal(await s.saver.flush(), null);
  s.saver.change("a");
  s.saver.reset();
  assert.equal(s.saver.dirty(), false);
  assert.equal(s.waiting(), false);
});
