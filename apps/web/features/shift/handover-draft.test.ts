import { test } from "node:test";
import assert from "node:assert/strict";
import {
  addNote, buildDraft, classifyPm, compose, composedText, fitsLeadNotes, MAX_PER_KIND, MAX_TOP_STOPS, NO_EDITS, NO_SOURCES,
  parseComposed, parseEdits, pruneEdits, removeNote, togglePin, toggleStrike, type PmRow, type ShiftSources,
} from "./handover-draft";
import { mockReport } from "./mock";
import type { ShiftReport } from "./types";

const fact = (id: string, text: string) => ({ id, label: "", text, href: `/x/${id}` });
/** A synthetic shift 06:00-14:00 with five losses, two open tickets and one closed one. */
function shift(): ShiftReport {
  const r = mockReport();
  return { ...r, start_at: "2026-12-08T06:00:00Z", end_at: "2026-12-08T14:00:00Z", sections: [
    { key: "oee", title: "OEE", facts: [fact("oee", "OEE 70%"), fact("loss-1", "Top loss 1: Filler 1, Jam, 12 min in 2 stops"), fact("loss-2", "Top loss 2: Labeller, Web break, 40 min in 1 stops"),
      fact("loss-3", "Top loss 3: Capper, Torque, 25.5 min in 3 stops"), fact("loss-4", "Top loss 4: Palletiser, Wrap, 5 min in 1 stops"), fact("loss-5", "Top loss 5: Filler 1, Low air, 8 min in 1 stops")] },
    { key: "incidents", title: "Incidents", facts: [fact("inc-1", "Incident open: Jam on Filler 1"), fact("inc-2", "Incident resolved: Sensor, fixed by: cable"), fact("inc-3", "Incident open: Leak"), fact("hand-1", "Handover (Ana to Raj) on Jam: cam worn")] },
    { key: "parts", title: "Parts", facts: [fact("part-1", "Part used: 1756-IF16 x1")] },
    { key: "actions", title: "Actions", facts: [fact("iact-1", "Open action: Replace cam")] },
    { key: "process", title: "Process", facts: [fact("flag-1", "Out of spec at 11:20: Fill temp")] },
  ] };
}
const DAY = 86_400_000;
const START = Date.parse("2026-12-08T06:00:00Z"), END = Date.parse("2026-12-08T14:00:00Z");
const pm = (o: Partial<PmRow>): PmRow => ({ id: "p", title: "Grease", machine: "Filler 1", intervalDays: 7, lastDoneAt: null, href: null, ...o });

test("top stops are the biggest losses by minutes, at most three, each linked to its source", () => {
  const lines = buildDraft(shift()).filter((l) => l.kind === "stop");
  assert.equal(lines.length, MAX_TOP_STOPS);
  assert.deepEqual(lines.map((l) => l.id), ["stop:loss-2", "stop:loss-3", "stop:loss-1"]);
  assert.ok(lines.every((l) => l.href && l.source));
});

test("open tickets only: resolved incidents stay out, handover notes are kept", () => {
  const lines = buildDraft(shift()).filter((l) => l.kind === "ticket");
  assert.deepEqual(lines.map((l) => l.id), ["ticket:inc-1", "ticket:inc-3", "ticket:hand-1"]);
});

test("PM rule: done inside the shift, missed when the interval ran out, never called missed without history", () => {
  assert.equal(classifyPm(pm({ lastDoneAt: new Date(START + 3_600_000).toISOString() }), START, END), "done");
  assert.equal(classifyPm(pm({ lastDoneAt: new Date(START - 10 * DAY).toISOString() }), START, END), "missed");
  assert.equal(classifyPm(pm({ lastDoneAt: new Date(START - 2 * DAY).toISOString() }), START, END), null);
  assert.equal(classifyPm(pm({ lastDoneAt: null }), START, END), null);
  assert.equal(classifyPm(pm({ intervalDays: null, lastDoneAt: new Date(START - 99 * DAY).toISOString() }), START, END), null);
});

test("every source becomes lines of its own kind; a missing source adds nothing", () => {
  const src: ShiftSources = { ...NO_SOURCES,
    workOrders: [{ id: "wo1", text: "Work order WO-1 open: Replace belt", href: "/wo/1" }],
    pms: [pm({ id: "a", lastDoneAt: new Date(START + 1000).toISOString() }), pm({ id: "b", title: "Oil", lastDoneAt: new Date(START - 30 * DAY).toISOString() })],
    rounds: [{ id: "r1", text: "Round finding: Filler guard loose", href: null }],
    changeovers: [{ id: "c1", text: "Changeover Cola to Lemon, 42 min", href: null }],
    alerts: [{ id: "al1", text: "Alert: 1756-IF16 now Discontinued", href: "/alerts" }] };
  const kinds = buildDraft(shift(), src).map((l) => l.kind);
  for (const k of ["work_order", "pm_done", "pm_missed", "round", "changeover", "alert"] as const) assert.ok(kinds.includes(k), k);
  assert.equal(buildDraft(shift()).filter((l) => l.kind === "work_order").length, 0);
});

test("the builder is deterministic and caps each kind", () => {
  const many = Array.from({ length: 12 }, (_, i) => ({ id: `w${i}`, text: `WO ${i}`, href: null }));
  const src = { ...NO_SOURCES, workOrders: many };
  assert.deepEqual(buildDraft(shift(), src), buildDraft(shift(), src));
  assert.equal(buildDraft(shift(), src).filter((l) => l.kind === "work_order").length, MAX_PER_KIND);
});

test("edits: strike, pin, notes; struck lines leave the handover and a pin moves a line to Watch this", () => {
  const lines = buildDraft(shift());
  let e = toggleStrike(NO_EDITS, "stop:loss-1");
  e = togglePin(e, "ticket:inc-1");
  e = addNote(e, "  Ask   maintenance about the cam ", "n1");
  e = addNote(e, "   ", "n2");
  assert.equal(e.notes.length, 1);
  const s = compose(lines, e);
  assert.equal(s[0].heading, "Watch this");
  assert.deepEqual(s[0].items, ["Incident open: Jam on Filler 1"]);
  const text = composedText(s);
  assert.ok(!text.includes("Filler 1, Jam, 12 min"));
  assert.ok(text.includes("Notes from the outgoing supervisor\n- Ask maintenance about the cam"));
  assert.equal(text.match(/Incident open: Jam on Filler 1/g)?.length, 1);
});

test("striking a pinned line unpins it; pinning a struck line brings it back; a pinned note goes to Watch this", () => {
  let e = togglePin(NO_EDITS, "stop:loss-2");
  e = toggleStrike(e, "stop:loss-2");
  assert.deepEqual([e.struck, e.pinned], [["stop:loss-2"], []]);
  e = togglePin(e, "stop:loss-2");
  assert.deepEqual([e.struck, e.pinned], [[], ["stop:loss-2"]]);
  e = togglePin(addNote(NO_EDITS, "Check the cam", "n1"), "n1");
  assert.deepEqual(compose([], e), [{ heading: "Watch this", items: ["Check the cam"] }]);
  assert.deepEqual(removeNote(e, "n1"), NO_EDITS);
});

test("text reads back into the same sections; plain text still reads as sections", () => {
  const sections = compose(buildDraft(shift()), addNote(NO_EDITS, "Cam is worn", "n"));
  assert.deepEqual(parseComposed(composedText(sections)), sections);
  assert.deepEqual(parseComposed(null), []);
  assert.deepEqual(parseComposed("Cam is worn, replace it first"), [{ heading: "Cam is worn, replace it first", items: [] }]);
});

test("a full handover fits the report's lead-notes limit; longer text is refused, not cut", () => {
  assert.ok(fitsLeadNotes(composedText(compose(buildDraft(shift()), NO_EDITS))));
  assert.equal(fitsLeadNotes("x".repeat(4001)), false);
});

test("saved edits: bad data is ignored; edits for lines that are gone are dropped", () => {
  assert.deepEqual(parseEdits("not json"), NO_EDITS);
  assert.deepEqual(parseEdits(null), NO_EDITS);
  const e = parseEdits(JSON.stringify({ struck: ["a", 1], pinned: "x", notes: [{ id: "n", text: "t" }, { id: 2 }] }));
  assert.deepEqual(e, { struck: ["a"], pinned: [], notes: [{ id: "n", text: "t" }] });
  assert.deepEqual(pruneEdits({ struck: ["stop:loss-1", "gone"], pinned: ["n", "gone"], notes: [{ id: "n", text: "t" }] }, buildDraft(shift())),
    { struck: ["stop:loss-1"], pinned: ["n"], notes: [{ id: "n", text: "t" }] });
});
