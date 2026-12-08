import assert from "node:assert/strict";
import { test } from "node:test";
import {
  apTone, blankRow, canRelease, effectBars, formatBytes, kindOptions, parseNumbers, parseTags, resultsComplete,
  revTone, sectionTitle, sortedRuns, splitHistory, statusLabel,
} from "./logic";
import type { DoeStudy, Revision } from "./types";

const rev = (p: Partial<Revision>): Revision => ({
  id: "r", item_id: "i", label: "A", filename: "a.pdf", media_type: "application/pdf", size_bytes: 10, sha256: null,
  has_body: false, change_note: null, status: "draft", approver_name: null, released_by: null, released_at: null,
  superseded_at: null, created_at: "2026-12-01T00:00:00Z", previewable: true, file_path: "/f", ...p,
});

test("formatBytes", () => {
  assert.equal(formatBytes(null), "—");
  assert.equal(formatBytes(900), "900 B");
  assert.equal(formatBytes(2048), "2.0 KB");
  assert.equal(formatBytes(5 * 1024 * 1024), "5.0 MB");
});

test("tags parse from commas, trimmed, lowercased, unique", () => {
  assert.deepEqual(parseTags(" Press, hydraulics;press ,, "), ["press", "hydraulics"]);
});

test("revision tones and labels", () => {
  assert.equal(revTone("released"), "success");
  assert.equal(revTone("superseded"), "neutral");
  assert.equal(revTone("draft"), "info");
  assert.equal(statusLabel("superseded"), "Superseded");
});

test("release needs a draft and a named approver", () => {
  assert.equal(canRelease(rev({}), "  "), false);
  assert.equal(canRelease(rev({}), "Dana"), true);
  assert.equal(canRelease(rev({ status: "released" }), "Dana"), false);
});

test("history splits current, drafts and old", () => {
  const h = splitHistory([rev({ id: "a", status: "superseded" }), rev({ id: "b", status: "released" }), rev({ id: "c", status: "draft" })]);
  assert.equal(h.released?.id, "b");
  assert.equal(h.draft?.id, "c");
  assert.deepEqual(h.older.map((r) => r.id), ["a"]);
});

test("AP tone is red / amber / green with a text label", () => {
  assert.deepEqual(apTone("H"), { tone: "danger", label: "High" });
  assert.deepEqual(apTone("M"), { tone: "accent", label: "Medium" });
  assert.deepEqual(apTone(null), { tone: "neutral", label: "Not rated" });
});

test("blank FMEA row has every field", () => {
  const r = blankRow();
  assert.equal(r.severity, null);
  assert.equal(Object.keys(r).length, 14);
});

test("effect bars scale to the largest effect", () => {
  const bars = effectBars([{ term: "A", label: "Temp", abs_effect: 20, pct: 50, cumulative_pct: 50, significant: true },
    { term: "B", label: "Speed", abs_effect: 5, pct: 12.5, cumulative_pct: 62.5, significant: false }]);
  assert.equal(bars[0].width, 100);
  assert.equal(bars[1].width, 25);
});

test("parseNumbers reads replicate cells", () => {
  assert.deepEqual(parseNumbers("12.5, 13 ; 14"), [12.5, 13, 14]);
  assert.deepEqual(parseNumbers(""), []);
  assert.equal(parseNumbers("12, abc"), null);
});

test("runs sort by run order; results completeness per response", () => {
  const study = {
    design: { runs: [{ std_order: 1, run_order: 2, coded: [-1], actual: {} }, { std_order: 2, run_order: 1, coded: [1], actual: {} }] },
    responses: [{ name: "Y", unit: "", goal: "maximize", target: null }],
    results: { Y: { "1": [3], "2": [] } },
  } as unknown as DoeStudy;
  assert.deepEqual(sortedRuns(study).map((r) => r.std_order), [2, 1]);
  assert.deepEqual(resultsComplete(study), { Y: { filled: 1, total: 2 } });
});

test("section titles and kind options", () => {
  assert.equal(sectionTitle("known_issues"), "Known issues and fixes");
  assert.equal(kindOptions().length, 8);
});
