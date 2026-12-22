import assert from "node:assert/strict";
import { test } from "node:test";
import { createDraftWriter, createSaver, type SaveState } from "./saver";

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

test("autosave writes over the person's own draft and starts a new one when the server says it cannot", async () => {
  const calls: string[] = [];
  const api = {
    create: async (v: string) => { calls.push(`create ${v}`); return { layout: { version: 7, revision: 1 } }; },
    update: async (n: number, v: string) => {
      calls.push(`update ${n} ${v}`);
      if (v === "late") throw Object.assign(new Error("published"), { status: 409 });
      if (v === "down") throw Object.assign(new Error("down"), { status: 500 });
      return { layout: { version: n, revision: 2 } };
    },
  };
  const writer = createDraftWriter<string, { layout: { version: number; revision: number } }>(null, { version: 0, revision: 0 }, api);
  await writer.write("a");
  await writer.write("b");
  writer.use(3);
  await writer.write("late");
  await assert.rejects(writer.write("down"));
  assert.deepEqual(calls, ["create a", "update 7 b", "update 3 late", "create late", "update 7 down"]);
});

const saved = (version: number, revision: number) => ({ layout: { version, revision } });
const clash = () => Object.assign(new Error("changed"), { status: 409, code: "STORE_DRAFT_CHANGED" });

test("each save says which draft it saw", async () => {
  const calls: unknown[] = [];
  const writer = createDraftWriter<string, ReturnType<typeof saved>>(null, { version: 1, revision: 1 }, {
    create: async (v, seen) => { calls.push(["create", v, seen]); return saved(2, 1); },
    update: async (n, v, revision) => { calls.push(["update", n, v, revision]); return saved(n, revision! + 1); },
  });
  await writer.write("a");
  await writer.write("b");
  await writer.write("c");
  assert.deepEqual(calls, [["create", "a", { version: 1, revision: 1 }], ["update", 2, "b", 1], ["update", 2, "c", 2]]);
});

test("a draft saved somewhere else is never written over or replaced unasked", async () => {
  let created = 0;
  const writer = createDraftWriter<string, ReturnType<typeof saved>>(3, { version: 3, revision: 1 }, {
    create: async (_, seen) => { created++; return saved(seen.version + 1, 1); },
    update: async () => { throw clash(); },
  });
  await assert.rejects(writer.write("mine"), { code: "STORE_DRAFT_CHANGED" });
  assert.equal(created, 0);
  writer.use(null, { version: 3, revision: 4 });                       // the person chose to keep theirs as a new draft
  assert.equal((await writer.write("mine")).layout.version, 4);
});
