/** Pure helpers for the Manuals tab. No React, no fetch: unit-tested in logic.test.ts. */
import type { Manual, ManualJobResult, ManualPart } from "./types";

export const MAX_MANUAL_BYTES = 25 * 1024 * 1024;
export const AI_LABEL = "AI suggestion · needs review";
export const RULE_LABEL = "Read from parts table · needs review";
export const SCAN_LABEL = "Read from a scan · needs review";

/** Why a picked file cannot be uploaded, or null. The server checks again (PDF magic bytes). */
export function fileProblem(f: { name: string; size: number; type?: string }): string | null {
  if (!/\.pdf$/i.test(f.name)) return "Manuals must be PDF files.";
  if (f.size === 0) return "This file is empty.";
  if (f.size > MAX_MANUAL_BYTES) return "This PDF is larger than 25 MB. Upload the spare-parts chapter on its own.";
  return null;
}

export interface Split { pending: ManualPart[]; spares: ManualPart[]; rejected: ManualPart[] }

const byPage = (a: ManualPart, b: ManualPart) =>
  (a.document_id ?? "").localeCompare(b.document_id ?? "") || a.page - b.page || (a.line ?? 0) - (b.line ?? 0);

/** Pending rows: AI suggestions first (they need the closest look), then page order.
 *  Spare-parts list: confirmed rows by part number. */
export function splitRows(rows: ManualPart[]): Split {
  const pending = rows.filter((r) => r.status === "proposed")
    .sort((a, b) => Number(b.origin === "ai") - Number(a.origin === "ai") || byPage(a, b));
  const spares = rows.filter((r) => r.status === "confirmed")
    .sort((a, b) => (a.catalog_number ?? a.part_number).localeCompare(b.catalog_number ?? b.part_number));
  const rejected = rows.filter((r) => r.status === "rejected").sort(byPage);
  return { pending, spares, rejected };
}

export function counts(rows: ManualPart[]) {
  const pending = rows.filter((r) => r.status === "proposed");
  return {
    spares: rows.filter((r) => r.status === "confirmed").length,
    pending: pending.length,
    fromTables: pending.filter((r) => r.origin === "rule").length,
    aiSuggestions: pending.filter((r) => r.origin === "ai").length,
  };
}

/** The trust label shown next to a row. AI rows always carry the AI label. */
export function trustLabel(r: ManualPart): string {
  if (r.status === "confirmed") return "Confirmed by a person";
  if (r.status === "rejected") return "Rejected";
  if (r.from_scan) return SCAN_LABEL;
  return r.origin === "ai" ? AI_LABEL : RULE_LABEL;
}

export function confidencePct(c: number): string {
  return `${Math.round(Math.max(0, Math.min(1, c)) * 100)}%`;
}

/** Part number as the catalog stores it once confirmed (base + series), else as printed. */
export function displayPartNumber(r: ManualPart): string {
  if (r.status === "confirmed" && r.catalog_number) return r.series ? `${r.catalog_number}/${r.series}` : r.catalog_number;
  return r.part_number;
}

/** What still blocks Confirm, or null. Mirrors the API gate; the server decides. */
export function confirmProblem(r: ManualPart, manufacturerInput: string): string | null {
  if (r.status !== "proposed") return `This row is ${r.status}.`;
  if (!r.quote) return "No quoted line from the manual: this row can only be rejected.";
  if (!r.manufacturer && !manufacturerInput.trim()) return "Name the manufacturer: the manual does not.";
  return null;
}

/** Index (0-based) of the page line that holds the quote, or -1. Whitespace-insensitive. */
export function quoteLineIndex(lines: string[], quote: string | null, line: number | null): number {
  if (!quote) return -1;
  const squash = (s: string) => s.replace(/\s+/g, " ").trim();
  const q = squash(quote);
  if (line != null && line >= 1 && line <= lines.length && squash(lines[line - 1]).includes(q)) return line - 1;
  return lines.findIndex((l) => squash(l).includes(q));
}

/** Plain-language summary of a finished extract_manual_parts job. */
export function jobSummary(r: ManualJobResult): string[] {
  const out: string[] = [];
  const n = (k: number, one: string, many: string) => `${k} ${k === 1 ? one : many}`;
  out.push(`${n(r.rule_rows, "row", "rows")} read from parts tables and ${n(r.ai_rows, "AI suggestion", "AI suggestions")} added to the review list.`);
  if (r.duplicates) out.push(`${n(r.duplicates, "row was", "rows were")} already on the list and skipped.`);
  if (r.ai_dropped) out.push(`${n(r.ai_dropped, "AI suggestion was", "AI suggestions were")} dropped: the quoted line was not on the cited page.`);
  if (r.ai_status === "not_configured" && r.candidates) out.push(`AI is not set up, so ${n(r.candidates, "line", "lines")} outside parts tables were not read.`);
  if (r.ai_status === "ai_off" && r.candidates) out.push(`AI is off, so ${n(r.candidates, "line", "lines")} outside parts tables were not read.`);
  if (r.ai_status === "failed") out.push("The AI service did not answer. Rows from parts tables were still added; upload again later for the rest.");
  if (r.truncated) out.push(`Only the first ${r.pages_read} of ${r.page_count} pages were read.`);
  if (r.active_content.length) out.push(`This PDF contains ${r.active_content.join(", ")}. It was not run; only the text was read.`);
  if (r.scan_pages) {
    const all = (r.text_pages ?? 0) + r.scan_pages;
    out.push(`${r.text_pages ?? 0} of ${all} pages have text. ${n(r.scan_pages, "page is a picture (a scan)", "pages are pictures (scans)")}.`);
    out.push(r.scan_state === "unavailable"
      ? "This server has no OCR program, so the pictures were not read. Add parts and fault codes by hand below."
      : "The pictures are read a few pages at a time; progress is under Manuals below. You can leave this page and come back.");
  }
  if (r.rule_rows + r.ai_rows + r.duplicates === 0 && !r.scan_pages) out.push("No parts were found in the text of this manual. You can add them by hand below.");
  return out;
}

/** What a manual's pages are: how many have text, how many are pictures, and how far those are read. Null when
 *  it was uploaded before pages were counted. */
export function scanSummary(m: Manual): string | null {
  if (m.text_pages == null) return null;
  const scans = m.scan_pages ?? 0;
  if (!scans) return `All ${m.page_count ?? m.text_pages} pages have text.`;
  const head = `${m.text_pages} pages with text, ${scans} pictures (scans)`;
  const failed = m.scan_failed ? ` ${m.scan_failed} could not be read.` : "";
  if (m.scan_state === "unavailable") return `${head}. Not read: this server has no OCR program.`;
  if (m.scan_state === "done") return `${head}. All read.${failed}`;
  if (m.scan_stalled) return `${head}. Reading stopped at ${m.scan_done ?? 0} of ${scans}.${failed}`;
  return `${head}. Reading ${m.scan_done ?? 0} of ${scans}.${failed}`;
}

export const isReading = (m: Manual) => m.scan_state === "reading" && !m.scan_stalled;

export function fmtBytes(b: number | null): string {
  if (b == null) return "—";
  if (b < 1024 * 1024) return `${Math.max(1, Math.round(b / 1024))} KB`;
  return `${(b / (1024 * 1024)).toFixed(1)} MB`;
}

/** The page a citation link names (?document=…&page=…), as a row the page viewer can open; null when the link names none. */
export function citedPage(documentId: string | null | undefined, page: string | null | undefined): ManualPart | null {
  const n = Number(page);
  if (!documentId || !Number.isInteger(n) || n < 1) return null;
  return {
    id: `cited-${documentId}-${n}`, status: "confirmed", origin: "rule", label: `Page ${n}`, part_number: "", catalog_number: null,
    series: null, description: null, quantity: null, manufacturer: null, document_id: documentId, page: n, line: null, quote: null,
    confidence: 1, model: null, catalog_part_id: null,
  };
}
