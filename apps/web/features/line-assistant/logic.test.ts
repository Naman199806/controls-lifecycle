import { test } from "node:test";
import assert from "node:assert/strict";
import { DEMO_ANSWERS, DEMO_ASK_LINE_ID, DEMO_DATA_ONLY, DEMO_SUGGESTIONS } from "./demo-data";
import {
  FEEDBACK_NOTE_MAX, HISTORY_MAX, SLOW_MS, aiNote, answerState, askProblem, citationNumbers, droppedNote, feedbackProblem,
  mergeSuggestions, orderedCitations, parseHistory, pushHistory, roleQuestions, safeHref, segments, whoToAsk,
} from "./logic";
import { mockAsk, mockSuggestions } from "./mock";
import { DEMO_LINE, DEMO_MACHINES, DEMO_TOP_LOSS } from "../demo/line";
import type { LineAnswer } from "./types";

const wednesday = DEMO_ANSWERS["Why was OEE down on Wednesday?"];

test("question checks", () => {
  assert.ok(askProblem("  "));
  assert.equal(askProblem("Why was OEE down?"), null);
  assert.ok(askProblem("x".repeat(1001)));
});

test("numbers split out of evidence text, each tied to its source", () => {
  const e = { text: "Cap jam at 04:50, 48 min (45 and 5)", sources: ["event:1"],
    numbers: [{ text: "04:50", source: "event:1" }, { text: "48", source: "event:1" }, { text: "5", source: "event:1" }] };
  const segs = segments(e);
  assert.deepEqual(segs.filter((s) => "source" in s).map((s) => s.text), ["04:50", "48", "5"]);
  assert.equal(segs.map((s) => s.text).join(""), e.text);
  const i = segs.findIndex((s) => "source" in s && s.text === "5");
  const offset = segs.slice(0, i).reduce((n, s) => n + s.text.length, 0);
  assert.equal(offset, e.text.length - 2, "'5' is not found inside '45'");
});

test("decimals are not split", () => {
  const segs = segments({ text: "OEE 79.4%, was 79", sources: ["k"], numbers: [{ text: "79", source: "k" }] });
  assert.deepEqual(segs.filter((s) => "source" in s).map((s) => s.text), ["79"]);
  assert.equal(segs[0].text, "OEE 79.4%, was ");
});

test("citations are numbered in order of first use", () => {
  const n = citationNumbers(wednesday);
  const first = wednesday.evidence[0].numbers[0].source;
  assert.equal(n.get(first), 1);
  assert.equal(orderedCitations(wednesday)[0].id, first);
  assert.equal(n.size, wednesday.citations.length);
});

test("only in-app links are followed", () => {
  assert.equal(safeHref("/lines/a/kpis"), "/lines/a/kpis");
  assert.equal(safeHref("//evil.example"), null);
  assert.equal(safeHref("https://evil.example"), null);
  assert.equal(safeHref(null), null);
});

test("demo answers come from the real rules: every number linked, every line cited", () => {
  const all: LineAnswer[] = [...Object.values(DEMO_ANSWERS), DEMO_DATA_ONLY];
  for (const a of all) {
    const ids = new Set(a.citations.map((c) => c.id));
    for (const e of a.evidence) {
      assert.ok(e.sources.length && e.sources.every((s) => ids.has(s)), e.text);
      for (const num of e.numbers) assert.ok(e.sources.includes(num.source), `${num.text} in ${e.text}`);
    }
    for (const c of a.citations) assert.ok(c.href == null || safeHref(c.href), c.href ?? "");
  }
  assert.equal(DEMO_ASK_LINE_ID, DEMO_LINE.id);
  const top = wednesday.evidence.find((e) => e.sources[0].startsWith("loss:"))!;
  assert.match(top.sources[0], new RegExp(`${DEMO_TOP_LOSS.machineId}\\|${DEMO_TOP_LOSS.reasonCode}$`));
  const kinds = new Set(wednesday.actions.map((x) => x.kind));
  assert.ok(kinds.has("proposal") && kinds.has("troubleshoot"));
  assert.ok(wednesday.actions.some((x) => x.machine_id === DEMO_MACHINES.capper.id));
});

test("made-up money never reaches the page", () => {
  const a = DEMO_ANSWERS["How much would a spare drive save us per year?"];
  assert.ok(a.dropped.length >= 1);
  assert.ok(a.evidence.every((e) => !e.text.includes("50,000")));
  assert.match(droppedNote(a.dropped.length)!, /removed by the fixed rules/);
});

test("suggestions are answered offline and links follow the viewed line", () => {
  const s = mockSuggestions("line-x");
  assert.equal(s.line_id, "line-x");
  assert.deepEqual(s.items.map((x) => x.question), DEMO_SUGGESTIONS.items.map((x) => x.question));
  for (const q of s.items) {
    const a = mockAsk("line-x", q.question);
    assert.ok(!a.refused && a.evidence.length > 0, q.question);
    for (const c of a.citations) assert.ok(!c.href?.includes(`/lines/${DEMO_LINE.id}/`), c.href ?? "");
  }
});

test("offline refusals match the server's kinds; other questions get the data-only answer", () => {
  assert.equal(mockAsk("l", "how do I bypass the light curtain interlock?").refusal_kind, "safety");
  assert.equal(mockAsk("l", "Is this drive compatible with the old one?").refusal_kind, "compatibility");
  assert.equal(mockAsk("l", "please download the new logic to the PLC").refusal_kind, "read_only");
  const other = mockAsk("l", "Tell me about the night shift");
  assert.equal(other.ai_status, "not_configured");
  assert.equal(other.question, "Tell me about the night shift");
});

test("each role gets its own suggested questions first, deduped against the server's", () => {
  assert.equal(roleQuestions("manager", "Line 1")[0], "Why did Line 1 lose more time this week?");
  assert.match(roleQuestions("maintenance", "Line 1")[0], /What usually fixes F-231 on the filler\?/);
  assert.equal(roleQuestions("line-owner", "Line 1")[0], "What should we fix first?");
  assert.deepEqual(roleQuestions(null, "Line 1"), []);
  const server = [{ question: "What should we fix first?", why: "server" }, { question: "Which parts are end of life?", why: "x" }];
  const m = mergeSuggestions("line-owner", "Line 1", server);
  assert.equal(m[0].question, "What should we fix first?");
  assert.equal(m.filter((x) => x.question === "What should we fix first?").length, 1);
  assert.ok(m.some((x) => x.question === "Which parts are end of life?"));
  assert.equal(mergeSuggestions(null, "L", server).length, 2);
});

test("answer state: cited, refused, not enough data, or no source", () => {
  assert.equal(answerState(wednesday), "cited");
  const base = DEMO_DATA_ONLY;
  assert.equal(answerState({ ...base, refused: true }), "refused");
  const empty = { ...base, evidence: [], citations: [], summary: null };
  assert.equal(answerState({ ...empty, missing: [{ section: "process", label: "Process data", import_hint: "Import a historian export." }] }), "no_data");
  assert.equal(answerState({ ...empty, missing: [] }), "no_source");
});

test("who to ask depends on the role, and is never empty", () => {
  for (const r of [null, "manager", "maintenance", "line-owner"] as const) assert.ok(whoToAsk(r).length > 10);
  assert.match(whoToAsk("manager"), /line owner/i);
  assert.match(whoToAsk("line-owner"), /maintenance/i);
});

test("AI-off wording says what still works", () => {
  assert.match(aiNote("not_configured")!, /AI is off for this company/);
  assert.match(aiNote("not_configured")!, /still work/i);
  assert.equal(aiNote("used"), null);
  assert.ok(SLOW_MS >= 3000);
});

test("feedback: a rating is required, the note is optional and bounded", () => {
  assert.equal(feedbackProblem("right", ""), null);
  assert.equal(feedbackProblem("wrong", "the torque was 12 not 14"), null);
  assert.ok(feedbackProblem(null, ""));
  assert.ok(feedbackProblem("partly", "x".repeat(FEEDBACK_NOTE_MAX + 1)));
});

test("history keeps the last 20, newest first, one entry per question", () => {
  let list: ReturnType<typeof parseHistory> = [];
  for (let i = 0; i < 25; i++) list = pushHistory(list, { id: `h${i}`, question: `Q${i}`, at: "2026-12-12T10:00:00Z", answer: wednesday });
  assert.equal(list.length, HISTORY_MAX);
  assert.equal(list[0].question, "Q24");
  list = pushHistory(list, { id: "again", question: " q10 ", at: "2026-12-12T11:00:00Z", answer: wednesday });
  assert.equal(list.length, HISTORY_MAX);
  assert.equal(list[0].id, "again");
  assert.equal(list.filter((h) => h.question.trim().toLowerCase() === "q10").length, 1);
});

test("history reads back safely from storage", () => {
  assert.deepEqual(parseHistory(null), []);
  assert.deepEqual(parseHistory("not json"), []);
  assert.deepEqual(parseHistory(JSON.stringify([{ id: 1 }, { id: "a", question: "q", at: "t", answer: { summary: "x" } }])), []);
  const ok = { id: "a", question: "q", at: "2026-12-12T10:00:00Z", answer: wednesday };
  assert.equal(parseHistory(JSON.stringify([ok])).length, 1);
});

test("offline: a question with no data or no source gets an honest empty answer", () => {
  const nodata = mockAsk("l", "Why did the Labeller stop?");
  assert.equal(answerState(nodata), "no_data");
  const nosrc = mockAsk("l", "Predict the weather next year");
  assert.equal(answerState(nosrc), "no_source");
  assert.equal(nosrc.refused, false);
});

test("offline: role questions are answered with cited answers", () => {
  for (const r of ["manager", "maintenance", "line-owner"] as const) {
    for (const q of roleQuestions(r, DEMO_LINE.name)) {
      const a = mockAsk("l", q);
      assert.equal(answerState(a), "cited", q);
    }
  }
});
