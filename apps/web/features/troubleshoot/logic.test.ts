import { test } from "node:test";
import assert from "node:assert/strict";
import {
  aiNote, askProblem, checkedCitations, citationNumbers, extraFound, fileProblem, fmtDowntime, jobSummary, likelihoodOf, matchCodes, normalizeCode,
  orderedCitations, orderedSafety, prefillCode, shelfLabel,
} from "./logic";
import { MOCK_LIBRARY, mockAnswer } from "./mock";

test("askProblem needs a code or a question, within limits", () => {
  assert.match(askProblem("", "  ") ?? "", /fault code/);
  assert.equal(askProblem("E-101", ""), null);
  assert.equal(askProblem("", "press stopped"), null);
  assert.match(askProblem("X".repeat(41), "") ?? "", /40/);
  assert.match(askProblem("", "x".repeat(1001)) ?? "", /1000/);
});

test("fileProblem accepts PDFs up to 25 MB only", () => {
  assert.equal(fileProblem({ name: "Alarms.PDF", size: 10 }), null);
  assert.match(fileProblem({ name: "alarms.xlsx", size: 10 }) ?? "", /PDF/);
  assert.match(fileProblem({ name: "a.pdf", size: 0 }) ?? "", /empty/);
  assert.match(fileProblem({ name: "a.pdf", size: 26 * 1024 * 1024 }) ?? "", /25 MB/);
});

test("extraFound leaves out what is already a source", () => {
  const a = mockAnswer("m", "E-101", "");
  const place = (source_id: string) => ({ source_id, kind: "manual" as const, label: "SAMPLE p.1", quote: "Clamp", page: 1 });
  assert.deepEqual(extraFound({ ...a, found: [place(a.citations[0].id), place("manual:x:p9")] }).map((f) => f.source_id), ["manual:x:p9"]);
  assert.deepEqual(extraFound({ ...a, found: undefined }), []);
  assert.equal(checkedCitations({ ...a, citations: [], found: [place("manual:x:p9")] })[0].quote, "Clamp");
});

test("normalizeCode matches the parser's key", () => {
  assert.equal(normalizeCode("E-101"), "E101");
  assert.equal(normalizeCode("e 0101"), "E101");
  assert.equal(normalizeCode("AL.016"), "AL16");
  assert.equal(normalizeCode("0x1A"), "0X1A");
});

test("matchCodes suggests library codes by prefix", () => {
  assert.deepEqual(matchCodes(MOCK_LIBRARY, "e1").map((f) => f.code), ["E-101", "E-102"]);
  assert.deepEqual(matchCodes(MOCK_LIBRARY, "e-3").map((f) => f.code), ["E-310"]);
  assert.deepEqual(matchCodes(MOCK_LIBRARY, ""), []);
});

test("an answer numbers its sources in order of first use, and every item cites a listed source", () => {
  const a = mockAnswer("mach-press", "E-101", "");
  const nums = citationNumbers(a);
  assert.equal(nums.get(a.causes[0].sources[0]), 1);
  assert.deepEqual([...nums.values()], [1, 2, 3]);
  assert.deepEqual(orderedCitations(a).map((c) => nums.get(c.id)), [1, 2, 3]);
  const ids = new Set(a.citations.map((c) => c.id));
  for (const i of [...a.causes, ...a.checks, ...a.fix_steps]) assert.ok(i.sources.every((s) => ids.has(s)));
});

test("safety: lockout/tagout comes first; bypass and controller writes are refused", () => {
  const a = mockAnswer("mach-press", "E-101", "");
  assert.equal(orderedSafety(a.safety)[0].key, "loto");
  const bypass = mockAnswer("mach-press", "", "How do I bypass the guard door switch?");
  assert.ok(bypass.refused && bypass.safety.some((s) => s.key === "guards"));
  const write = mockAnswer("mach-press", "", "force the output bit on");
  assert.ok(write.refused && write.safety[0].key === "read_only");
  assert.deepEqual(orderedSafety([{ key: "guards" }, { key: "high_voltage" }, { key: "loto" }]).map((s) => s.key),
    ["loto", "high_voltage", "guards"]);
});

test("unknown problems say they are not covered", () => {
  const a = mockAnswer("mach-press", "Z-9", "");
  assert.ok(a.not_covered && a.causes.length === 0 && a.citations.length === 0);
});

test("small labels", () => {
  assert.equal(shelfLabel(null), "No storeroom checked");
  assert.equal(shelfLabel(0), "None on the shelf");
  assert.equal(shelfLabel(2), "2 on the shelf");
  assert.equal(fmtDowntime(45), "45 min down");
  assert.equal(fmtDowntime(240), "4 h down");
  assert.equal(fmtDowntime(90), "1 h 30 min down");
  assert.equal(likelihoodOf({ text: "x", sources: [] }), "medium");
  const a = mockAnswer("m", "E-101", "");
  assert.equal(aiNote(a), null);
  assert.match(aiNote({ ...a, ai_status: "not_configured" }) ?? "", /not set up/);
  assert.deepEqual(jobSummary({ document_id: "d", machine_id: "m", filename: "f.pdf", pages_read: 1, tables: 1, rule_rows: 1,
    ai_rows: 0, duplicates: 2, ai_status: "not_configured" }),
  ["Read 1 page, 1 alarm table.", "1 code from tables, 0 AI suggestions waiting in Review.", "2 already read before.",
    "AI is not set up: only the tables were read."]);
});

test("prefillCode takes ?code=, else ?fault=, trimmed and capped", () => {
  assert.equal(prefillCode({ code: " E-415 ", fault: "X" }), "E-415");
  assert.equal(prefillCode({ code: null, fault: " F 12 " }), "F 12");
  assert.equal(prefillCode({ code: "  ", fault: "F12" }), "F12");
  assert.equal(prefillCode({ code: null, fault: null }), "");
  assert.equal(prefillCode({ code: null, fault: "x".repeat(60) }).length, 40);
});

test("brief 266: the work order link carries the machine and the fault code, and a way back", async () => {
  const { workOrderHref } = await import("./logic");
  const href = workOrderHref("mach-press", "E-415");
  const q = new URL(href, "http://x").searchParams;
  assert.equal(new URL(href, "http://x").pathname, "/tickets/new");
  assert.equal(q.get("kind"), "work_order");
  assert.equal(q.get("machine"), "mach-press");
  assert.equal(q.get("from"), "fault");
  assert.equal(q.get("fault"), "E-415");
  assert.equal(q.get("back"), "/machines/mach-press/troubleshoot?code=E-415");
  const none = new URL(workOrderHref("mach-press"), "http://x").searchParams;
  assert.equal(none.get("fault"), null);
  assert.equal(none.get("back"), "/machines/mach-press/troubleshoot");
});
