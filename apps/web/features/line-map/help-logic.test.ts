import assert from "node:assert/strict";
import { test } from "node:test";
import { ApiError } from "../../lib/api/client";
import { flush, makeItem, memoryQueueStore } from "../offline/queue";
import { causeChips, EMPTY_DRAFT, helpItem, onItClaims, onItMarks, sendHelp, showCard, type HelpSender } from "./help-logic";

const at = "2026-12-20T10:42:00Z";
const claim = (machine_id: string, user_name: string, mine = false) => ({ machine_id, user_name, taken_at: at, mine });
const words = (name: string) => `On it: ${name}`;

test("who is on it is a mark beside what the map already marks", () => {
  const marks = new Map([["a", [{ overlay: "pm" as const, level: 1 as const, text: "PM due" }]]]);
  const got = onItMarks(marks, [claim("a", "Ana"), claim("b", "Ben")], (c) => words(c.user_name));
  assert.deepEqual(got.get("a")!.map((m) => m.text), ["On it: Ana", "PM due"]);
  assert.deepEqual(got.get("b")!.map((m) => m.text), ["On it: Ben"]);
  assert.equal(onItMarks(marks, [], (c) => c.user_name), marks, "nothing to add keeps the same object");
});

test("a tap or a release still waiting on the phone shows at once", () => {
  const queued = [helpItem({ op: "take", machineId: "b", yourName: "Ben" }, "Capper", at), helpItem({ op: "release", machineId: "a" }, "Filler", at)];
  assert.deepEqual(onItClaims([claim("a", "Ana", true)], queued).map((c) => [c.machine_id, c.user_name, c.mine]), [["b", "Ben", true]]);
});

test("causes offered: what was done before, then what the signals suggest, each once", () => {
  const got = causeChips([{ what: "Threaded the film" }, { what: "Film broke" }], { suggested: { id: "film", label: "Film broke" }, tiles: [{ id: "jam", label: "Jam at infeed" }] });
  assert.deepEqual(got, [
    { text: "Threaded the film", reasonId: null }, { text: "Film broke", reasonId: "film" }, { text: "Jam at infeed", reasonId: "jam" }]);
});

test("the card stays while somebody types, after the machine has restarted", () => {
  assert.equal(showCard({ stopped: true, claim: false, draft: EMPTY_DRAFT }), true);
  assert.equal(showCard({ stopped: false, claim: false, draft: EMPTY_DRAFT }), false);
  assert.equal(showCard({ stopped: false, claim: true, draft: EMPTY_DRAFT }), true);
  assert.equal(showCard({ stopped: false, claim: false, draft: { ...EMPTY_DRAFT, open: true } }), true);
});

test("offline and back: sent in the order made, once, and a taken machine is told, not dropped", async () => {
  const sent: string[] = [];
  const sender: HelpSender = {
    take: async (id) => { if (id === "taken") throw new ApiError("HTTP_409", "Ana is already on it.", 409, null); sent.push(`take ${id}`); return { on_it: null, ran_again: id === "ran" }; },
    release: async (id) => { sent.push(`release ${id}`); },
    fix: async (id, body) => { sent.push(`fix ${id} ${body.client_id}`); },
    ask: async (id, body) => { sent.push(`ask ${id} ${body.client_id}`); },
  };
  const fix = helpItem({ op: "fix", machineId: "a", yourName: "Ben", fix: { stop_id: "s1", cause: "", fix_text: "Cleared it", parts: [] } }, "Filler", "2026-12-20T10:02:00Z");
  const items = [
    helpItem({ op: "take", machineId: "a", yourName: "Ben" }, "Filler", "2026-12-20T10:00:00Z"), fix,
    helpItem({ op: "take", machineId: "taken", yourName: "Ben" }, "Capper", "2026-12-20T10:03:00Z"),
    helpItem({ op: "take", machineId: "ran", yourName: "Ben" }, "Packer", "2026-12-20T10:04:00Z"),
  ];
  const r = await flush(items, { machine_help: (i) => sendHelp(i, sender, { ranAgain: "It was running again." }) }, memoryQueueStore(items));
  assert.deepEqual(sent, ["take a", `fix a ${fix.id}`, "take ran"]);
  assert.deepEqual(r.items.map((x) => [x.status, x.message]), [["conflict", "Ana is already on it."], ["conflict", "It was running again."]]);
});

test("no signal keeps it queued", async () => {
  const offline = async () => { throw new ApiError("CLIENT_NETWORK", "No connection", 0, null); };
  const item = makeItem({ kind: "machine_help", target: "machine:a", label: "x", payload: { op: "release", machineId: "a" } });
  const r = await flush([item], { machine_help: (i) => sendHelp(i, { take: offline, release: offline, fix: offline, ask: offline }, { ranAgain: "" }) }, memoryQueueStore([item]));
  assert.equal(r.offline, true);
  assert.equal(r.items[0].status, "waiting");
});
