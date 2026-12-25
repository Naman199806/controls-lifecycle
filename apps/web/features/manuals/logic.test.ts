import { test } from "node:test";
import assert from "node:assert/strict";
import {
  AI_LABEL, RULE_LABEL, confidencePct, confirmProblem, counts, displayPartNumber, fileProblem, fmtBytes, jobSummary,
  quoteLineIndex, splitRows, trustLabel,
} from "./logic";
import { isReading, scanLines, scanSummary, unreadNotice } from "./scan-logic";
import { MOCK_PAGES, mockManuals, seedManualDb, seedParts } from "./mock";
import { mockScans } from "./scan-mock";
import type { ManualJobResult, ManualPart } from "./types";

const part = (p: Partial<ManualPart>): ManualPart => ({ ...seedParts()[1], ...p });

const job = (p: Partial<ManualJobResult> = {}): ManualJobResult => ({
  document_id: "d", machine_id: "m", filename: "m.pdf", pages_read: 4, page_count: 4, truncated: false, active_content: [],
  tables: 2, rule_rows: 6, ai_rows: 2, duplicates: 0, candidates: 2, candidates_truncated: false, ai_status: "used",
  ai_calls: 1, ai_dropped: 0, ai_skipped_lines: 0, model: "m", ...p,
});

test("fileProblem accepts PDFs up to 25 MB only", () => {
  assert.equal(fileProblem({ name: "Manual.PDF", size: 10 }), null);
  assert.match(fileProblem({ name: "manual.docx", size: 10 }) ?? "", /PDF/);
  assert.match(fileProblem({ name: "m.pdf", size: 0 }) ?? "", /empty/);
  assert.match(fileProblem({ name: "m.pdf", size: 26 * 1024 * 1024 }) ?? "", /25 MB/);
});

test("splitRows: AI suggestions first in the review list, spare-parts list by part number", () => {
  const s = splitRows(seedParts());
  assert.deepEqual(s.pending.map((r) => r.id), ["mp-7", "mp-8", "mp-2", "mp-3", "mp-4", "mp-6"]);
  assert.deepEqual(s.spares.map((r) => r.part_number), ["1756-L61/B", "FX3U-32M"]);
  assert.equal(s.rejected.length, 0);
});

test("counts feed the stat tiles", () => {
  assert.deepEqual(counts(seedParts()), { spares: 2, pending: 6, fromTables: 4, aiSuggestions: 2 });
});

test("trust labels: AI rows always say AI suggestion, never compatible", () => {
  assert.equal(trustLabel(part({ origin: "ai" })), AI_LABEL);
  assert.equal(trustLabel(part({ origin: "rule" })), RULE_LABEL);
  assert.equal(trustLabel(part({ status: "confirmed" })), "Confirmed by a person");
  for (const r of seedParts()) assert.doesNotMatch(trustLabel(r), /compatible|safe/i);
});

test("displayPartNumber uses the catalog form once confirmed", () => {
  assert.equal(displayPartNumber(seedParts()[0]), "1756-L61/B");
  assert.equal(displayPartNumber(part({ status: "confirmed", catalog_number: "6ES7315-2AH14-0AB0", series: null })), "6ES7315-2AH14-0AB0");
  assert.equal(displayPartNumber(part({ part_number: "6ES7 315" })), "6ES7 315");
});

test("confirmProblem mirrors the API gate", () => {
  assert.equal(confirmProblem(part({ manufacturer: "Siemens" }), ""), null);
  assert.match(confirmProblem(part({ manufacturer: null }), " ") ?? "", /manufacturer/);
  assert.equal(confirmProblem(part({ manufacturer: null }), "Festo"), null);
  assert.match(confirmProblem(part({ quote: null }), "x") ?? "", /only be rejected/);
  assert.match(confirmProblem(part({ status: "confirmed" }), "") ?? "", /confirmed/);
});

test("quoteLineIndex finds the quoted line, whitespace-insensitive, preferring the cited line", () => {
  const lines = MOCK_PAGES[12];
  assert.equal(quoteLineIndex(lines, lines[1], 2), 1);
  assert.equal(quoteLineIndex(lines, "Replace the drive belt (order no. BLT-5521-A, 1 pc)", 9), 1);
  assert.equal(quoteLineIndex(["a   b  c"], "a b c", null), 0);
  assert.equal(quoteLineIndex(lines, "nowhere", 1), -1);
  assert.equal(quoteLineIndex(lines, null, 1), -1);
});

test("jobSummary explains what happened in plain words", () => {
  assert.deepEqual(jobSummary(job()), ["6 rows read from parts tables and 2 AI suggestions added to the review list."]);
  const s = jobSummary(job({ rule_rows: 1, ai_rows: 0, ai_dropped: 1, duplicates: 2, ai_status: "not_configured",
    active_content: ["JavaScript"], truncated: true, pages_read: 500, page_count: 620 }));
  assert.equal(s[0], "1 row read from parts tables and 0 AI suggestions added to the review list.");
  assert.ok(s.some((x) => x.includes("2 rows were already on the list")));
  assert.ok(s.some((x) => x.includes("quoted line was not on the cited page")));
  assert.ok(s.some((x) => x.includes("AI is not set up")));
  assert.ok(s.some((x) => x.includes("first 500 of 620 pages")));
  assert.ok(s.some((x) => x.includes("contains JavaScript. It was not run")));
  assert.match(jobSummary(job({ rule_rows: 0, ai_rows: 0 })).at(-1) ?? "", /No parts were found/);
});

test("confidence and size formatting", () => {
  assert.equal(confidencePct(0.856), "86%");
  assert.equal(confidencePct(2), "100%");
  assert.equal(fmtBytes(2_480_000), "2.4 MB");
  assert.equal(fmtBytes(900), "1 KB");
  assert.equal(fmtBytes(null), "—");
});

test("mock: confirm needs a manufacturer when the manual names none, then counts move", () => {
  const db = seedManualDb();
  assert.throws(() => mockManuals.confirm(db, "mach-press", "mp-7"), /manufacturer/);
  const r = mockManuals.confirm(db, "mach-press", "mp-7", "allen bradley");
  assert.equal(r.manufacturer, "Rockwell Automation");
  assert.throws(() => mockManuals.confirm(db, "mach-press", "mp-7"), /not proposed/);
  mockManuals.reject(db, "mach-press", "mp-4", "OEM-only assembly");
  assert.deepEqual(db.manuals["mach-press"].map((m) => [m.proposed, m.confirmed, m.rejected]), [[4, 3, 1]]);
});

test("mock: uploading twice adds the rows once", () => {
  const db = seedManualDb();
  const first = mockManuals.upload(db, "mach-wrap", "w.pdf", 1000);
  const again = mockManuals.upload(db, "mach-wrap", "w.pdf", 1000);
  assert.equal(first.rule_rows, 6);
  assert.equal(again.rule_rows + again.ai_rows, 0);
  assert.equal(mockManuals.parts(db, "mach-wrap").length, 8);
});

// Brief 144: a citation link (?document=…&page=…) opens the cited page; anything else opens nothing.
test("citedPage turns a citation link into a page to open", async () => {
  const { citedPage } = await import("./logic");
  const p = citedPage("doc-manual-cp200", "14");
  assert.equal(p?.document_id, "doc-manual-cp200");
  assert.equal(p?.page, 14);
  assert.equal(p?.part_number, "");
  assert.equal(p?.quote, null);
  assert.equal(citedPage(null, "14"), null);
  assert.equal(citedPage("d", null), null);
  assert.equal(citedPage("d", "0"), null);
  assert.equal(citedPage("d", "x"), null);
});

test("the demo manual has the fault-table page that answers cite (p.14)", () => {
  const page = mockManuals.page("doc-manual-cp200", 14);
  assert.ok(page.lines.some((l) => l.includes("E-415")));
});

const manual = { document_id: "d", filename: "s.pdf", size_bytes: 1, created_at: "2026-12-24T00:00:00Z", proposed: 0, confirmed: 0, rejected: 0 };
const scan = { ...manual, page_count: 300, text_pages: 12, scan_pages: 288, scan_done: 40, scan_state: "reading" };

test("says how many pages have text and how many are pictures, and how far they are read", () => {
  assert.equal(scanSummary(scan), "12 pages with text, 288 pictures (scans). Reading 40 of 288.");
  assert.equal(scanSummary({ ...scan, scan_state: "done", scan_done: 288, scan_failed: 2 }), "12 pages with text, 288 pictures (scans). All read. 2 could not be read.");
  assert.ok(scanSummary({ ...scan, scan_state: "unavailable" })?.includes("no OCR program"));
  assert.ok(scanSummary({ ...scan, scan_stalled: true })?.includes("Reading stopped at 40 of 288"));
  assert.equal(isReading(scan), true);
  assert.equal(isReading({ ...scan, scan_stalled: true }), false);
  assert.equal(scanSummary(manual), null);
  assert.equal(scanSummary({ ...manual, page_count: 3, text_pages: 3, scan_pages: 0 }), "All 3 pages have text.");
});

test("offline, a scan upload gives rows marked as read from a scan, and typing by hand saves with its page", () => {
  const db = seedManualDb();
  const r = mockScans.upload(db, "mach-new", "sample-scan.pdf", 1000);
  assert.deepEqual([r.text_pages, r.scan_pages], [0, 4]);
  assert.match(scanLines(r).join(" "), /0 of 4 pages have text\. 4 pages are pictures/);
  const rows = mockManuals.parts(db, "mach-new");
  assert.deepEqual(rows.map((x) => [trustLabel(x), x.low_confidence]), [["Read from a scan · needs review", false], ["Read from a scan · needs review", true]]);
  assert.match(mockScans.placePicture(db, "mach-new", rows[0].id), /^data:image\//);
  mockScans.addPart(db, "mach-new", r.document_id, { page: 2, part_number: "LS-4471", manufacturer: "Sick" });
  const added = mockManuals.parts(db, "mach-new").at(-1)!;
  assert.deepEqual([added.status, added.origin, added.page, added.manufacturer], ["confirmed", "hand", 2, "SICK"]);
  assert.throws(() => mockScans.addPart(db, "mach-new", r.document_id, { page: 2, part_number: "LS-4471", manufacturer: "Sick" }), /already here/);
});

test("brief 348: scanned pages that look like tables but gave no rows are counted and named, with why and what to do", () => {
  const m = { document_id: "d", filename: "sample.pdf", size_bytes: 1, created_at: "2026-01-01T00:00:00Z", proposed: 0, confirmed: 0, rejected: 0, page_count: 6, text_pages: 0, scan_pages: 6, scan_done: 6, scan_state: "done" };
  assert.equal(unreadNotice(m), null);
  assert.equal(unreadNotice({ ...m, unread_tables: [] }), null);
  assert.equal(unreadNotice({ ...m, unread_tables: [{ page: 3, reason: "coarse" }] }),
    "1 page looks like a table but gave no rows: page 3 (scanned too coarsely). Scan at 200 dpi or more, or add by hand.");
  assert.equal(unreadNotice({ ...m, unread_tables: [{ page: 2, reason: "tilted" }, { page: 4, reason: "handwriting" }, { page: 5, reason: "unclear" }] }),
    "3 pages look like tables but gave no rows: page 2 (tilted), page 4 (handwriting or faint print), page 5 (rows could not be made out). Scan at 200 dpi or more, or add by hand.");
});
