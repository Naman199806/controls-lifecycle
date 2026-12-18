import { test } from "node:test";
import assert from "node:assert/strict";
import { captureProblem, KIND_INFO, parseQueue, prefill, queueBadge, readLastLine, shiftName, titleFor, toTicket, wentTo, writeLastLine, LAST_LINE_KEY } from "./quick";

const places = [
  { machine_id: "m1", machine: "Labeller", line_id: "line-a1", line: "Line A1" },
  { machine_id: "m2", machine: "Capper", line_id: "line-a1", line: "Line A1" },
  { machine_id: "m3", machine: "Filler", line_id: "line-b1", line: "Line B1" },
];
const at = (h: number, m = 5) => new Date(2026, 11, 18, h, m);
const me = { id: "u1", name: "Maria" };

test("shift follows the clock: 6-14, 14-22, 22-6", () => {
  assert.equal(shiftName(at(6, 0)), "1st shift");
  assert.equal(shiftName(at(13, 59)), "1st shift");
  assert.equal(shiftName(at(14, 0)), "2nd shift");
  assert.equal(shiftName(at(22, 0)), "3rd shift");
  assert.equal(shiftName(at(3, 0)), "3rd shift");
});

test("prefill: the machine on screen wins and brings its line", () => {
  const p = prefill({ contextMachineId: "m3", lastLineId: "line-a1", places, now: at(9, 7) });
  assert.deepEqual(p, { lineId: "line-b1", machineId: "m3", shift: "1st shift", time: "09:07" });
});

test("prefill: a line page wins over the remembered line; a machine of another line is dropped", () => {
  assert.equal(prefill({ contextLineId: "line-b1", lastLineId: "line-a1", places, now: at(9) }).lineId, "line-b1");
  assert.equal(prefill({ contextLineId: "line-b1", lastLineId: "line-a1", places, now: at(9) }).machineId, "");
});

test("prefill: last-used line, then the first line; unknown ids are ignored", () => {
  assert.equal(prefill({ lastLineId: "line-b1", places, now: at(9) }).lineId, "line-b1");
  assert.equal(prefill({ lastLineId: "gone", contextLineId: "also-gone", places, now: at(9) }).lineId, "line-a1");
  assert.deepEqual(prefill({ places: [], now: at(9) }).lineId, "");
});

test("last line is remembered per device and survives broken storage", () => {
  const mem: Record<string, string> = {};
  const s = { getItem: (k: string) => mem[k] ?? null, setItem: (k: string, v: string) => { mem[k] = v; } };
  writeLastLine("line-b1", s);
  assert.equal(mem[LAST_LINE_KEY], "line-b1");
  assert.equal(readLastLine(s), "line-b1");
  assert.equal(readLastLine({ getItem: () => { throw new Error("blocked"); }, setItem: () => {} }), null);
  assert.equal(readLastLine(null), null);
});

test("a stop with no words still gets a useful title and files as a stop on the machine", () => {
  const d = { kind: "stop" as const, text: "", place: places[0], line: null, shift: "1st shift", at: at(9, 7), photo: null };
  assert.equal(titleFor(d), "Stop · Labeller");
  const t = toTicket(d, me);
  assert.equal(t.machine_id, "m1");
  assert.equal(t.line_id, "line-a1");
  assert.equal(t.source?.kind, "stop");
  assert.equal(t.source?.label, "Stop captured, 1st shift, 09:07");
  assert.deepEqual(t.labels, ["capture", "stop"]);
  assert.equal(t.owner?.id, "u1");
});

test("what was said becomes the title; long text also goes to the description", () => {
  const base = { kind: "fault" as const, place: null, line: { id: "line-a1", name: "Line A1" }, shift: "2nd shift", at: at(15), photo: null };
  assert.equal(toTicket({ ...base, text: "F0033 on the capper" }, me).title, "F0033 on the capper");
  assert.equal(toTicket({ ...base, text: "F0033 on the capper" }, me).description, "");
  const long = toTicket({ ...base, text: "F0033 on the capper\nHappens after every changeover" }, me);
  assert.equal(long.title, "F0033 on the capper");
  assert.match(long.description!, /changeover/);
  assert.equal(long.priority, "high");
  assert.equal(long.line_name, "Line A1");
});

test("each kind maps to a ticket kind; ideas are improvements", () => {
  assert.equal(KIND_INFO.idea.ticket, "improvement");
  assert.equal(KIND_INFO.stop.ticket, "work_order");
});

test("a photo capture needs its photo; others do not need words", () => {
  assert.match(captureProblem({ kind: "photo", photo: null })!, /photo/i);
  assert.equal(captureProblem({ kind: "stop", photo: null }), null);
});

test("the queue ignores damage and the badge says what is waiting", () => {
  assert.deepEqual(parseQueue("{nope"), []);
  assert.deepEqual(parseQueue(JSON.stringify([{ id: "a" }, { id: "b", at: "x", ticket: { title: "t" } }])).map((q) => q.id), ["b"]);
  assert.equal(queueBadge(0), "");
  assert.equal(queueBadge(2), "Sending when online · 2");
});

test("the toast says where it went, or that it waits", () => {
  const d = { kind: "stop" as const, place: places[0], line: null };
  assert.equal(wentTo(d, false), "Stop logged on Line A1 › Labeller");
  assert.equal(wentTo(d, true), "Stop saved. Sending when online.");
  assert.equal(wentTo({ kind: "idea", place: null, line: null }, false), "Idea logged");
});
