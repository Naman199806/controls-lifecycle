import assert from "node:assert/strict";
import { test } from "node:test";
import { citedRecords, confirmBody, inLineMain, recordChip } from "./logic";
import { MESSAGES } from "./messages";
import { mockBrief, mockConfirm, mockDraft, mockSummaryView, resetMock } from "./mock";
import type { JobSummary } from "./types";

const DRAFT: JobSummary = {
  id: "js-1", incident_id: "inc-1", status: "draft", origin: "ai", label: "Draft", language: "en",
  draft_text: "Eye dirty: cleaned.", sentences: [{ text: "Eye dirty: cleaned.", cites: ["e1"] }], text: null,
  edited: false, confirmed_by_name: null, confirmed_at: null, filed: false, line_main_href: null,
  created_at: "2026-12-10T02:40:00Z",
};

test("both languages have every message", () => {
  assert.deepEqual(Object.keys(MESSAGES.es).sort(), Object.keys(MESSAGES.en).sort());
  for (const v of Object.values(MESSAGES.es)) assert.ok(v.trim().length > 0);
});

test("a line only links records the brief carries", () => {
  const b = mockBrief("inc-demo-open", "en");
  for (const line of b.lines) {
    const got = citedRecords(b, line);
    assert.equal(got.length, line.cites.length);
  }
  const ghost = { ...b.lines[0], cites: ["incident:nope", ...b.lines[0].cites] };
  assert.equal(citedRecords(b, ghost).length, b.lines[0].cites.length);
});

test("record chips say what the source is", () => {
  const r = { ref: "storeroom_item:1", slot: "part" as const, kind: "storeroom_item", title: "x", href: "/spares?q=x" };
  assert.equal(recordChip(r), "Storeroom");
  assert.equal(recordChip(r, "es"), "Almacén");
  assert.equal(recordChip({ ...r, kind: "incident", href: "/lines/l1/hub/i1" }), "Line main");
});

test("confirm sends no text for the draft as it is, the edit otherwise, nothing without a name", () => {
  assert.deepEqual(confirmBody(DRAFT, " Ana ", null), { your_name: "Ana" });
  assert.deepEqual(confirmBody(DRAFT, "Ana", " Eye dirty: cleaned. "), { your_name: "Ana" });
  assert.deepEqual(confirmBody(DRAFT, "Ana", "Eye dirty: cleaned and realigned."),
    { your_name: "Ana", text: "Eye dirty: cleaned and realigned." });
  assert.equal(confirmBody(DRAFT, "  ", null), null);
  assert.equal(confirmBody(DRAFT, "Ana", "   "), null);
  assert.equal(confirmBody({ ...DRAFT, status: "confirmed" }, "Ana", null), null);
});

test("only a confirmed, filed summary is in line main", () => {
  assert.equal(inLineMain(DRAFT), false);
  assert.equal(inLineMain({ ...DRAFT, status: "confirmed", filed: true }), true);
  assert.equal(inLineMain(null), false);
});

test("offline mock: draft is not filed until confirmed; Spanish brief keeps part numbers and the English safety source", async () => {
  resetMock();
  const es = mockBrief("inc-demo-open", "es");
  assert.equal(es.language, "es");
  const part = es.lines.find((l) => l.slot === "part");
  assert.ok(part && part.text.includes("0-902-07-411-0"));
  const safety = es.lines.find((l) => l.slot === "safety");
  assert.ok(safety?.source_text?.includes("lock out"));
  assert.equal(mockSummaryView("inc-demo-old").summary, null);
  const d = mockDraft("inc-demo-old", "en");
  assert.ok(d.summary && !d.summary.filed && d.summary.status === "draft");
  assert.ok(d.summary.sentences.length >= 2 && d.summary.sentences.length <= 4);
  const c = mockConfirm(d.summary.id, { your_name: "Ana", text: "Edited." });
  assert.ok(c.filed && c.edited && c.status === "confirmed" && c.text === "Edited.");
  assert.equal(mockSummaryView("inc-demo-old").summary?.status, "confirmed");
  assert.equal(mockSummaryView("inc-demo-open").stop_closed, false);
});
