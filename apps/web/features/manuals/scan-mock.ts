/** Offline pictures and hand entry (brief 332). Apart from ./mock so pages that only upload do not load it. */
import { ApiError } from "../../lib/api/client";
import { fullManufacturer, notFound, recount, row, SCAN_DOC, type MockManualDb } from "./mock";
import { SCAN_LABEL } from "./logic";
import type { HandFault, HandPart, ManualJobResult, ManualPart } from "./types";

/** A drawn stand-in for a picture of a scanned page or of one line on it. */
function picture(text: string, height: number): string {
  const safe = text.replace(/[<>&]/g, " ");
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="640" height="${height}"><rect width="100%" height="100%" fill="white"/><text x="12" y="${Math.round(height / 2)}" font-family="monospace" font-size="16">${safe}</text></svg>`;
  return `data:image/svg+xml;charset=utf-8,${encodeURIComponent(svg)}`;
}

/** A sample manual that is only pictures: its rows are "read from a scan", one of them hard to read. */
function upload(db: MockManualDb, machineId: string, filename: string, size: number): ManualJobResult {
  const scanned = (id: string, line: number, sure: number, p: Partial<ManualPart>) => row(`${machineId}-${id}`, 2, line, {
    document_id: SCAN_DOC, from_scan: true, ocr_confidence: sure, low_confidence: sure < 0.8, confidence: sure,
    label: SCAN_LABEL, ...p,
  });
  db.parts[machineId] = [...(db.parts[machineId] ?? []).filter((r) => r.document_id !== SCAN_DOC),
    scanned("scan-1", 3, 0.96, { part_number: "1756-IB16", quantity: 2, manufacturer: "Rockwell Automation", description: "Digital input module", quote: "1   1756-IB16   Digital input module   2   Rockwell" }),
    scanned("scan-2", 4, 0.42, { part_number: "BLT-5521-A", quantity: 1, description: "Drive belt", quote: "2   BLT-5521-A   Drive belt   1" })];
  db.manuals[machineId] = [...(db.manuals[machineId] ?? []).filter((m) => m.document_id !== SCAN_DOC),
    { document_id: SCAN_DOC, filename, size_bytes: size, created_at: new Date().toISOString(), proposed: 2, confirmed: 0,
      rejected: 0, page_count: 4, text_pages: 0, scan_pages: 4, scan_done: 4, scan_failed: 0, scan_state: "done",
      unread_tables: [{ page: 3, reason: "coarse" }] }];
  return {
    document_id: SCAN_DOC, machine_id: machineId, filename, pages_read: 4, page_count: 4, truncated: false, active_content: [],
    tables: 0, rule_rows: 0, ai_rows: 0, duplicates: 0, candidates: 0, candidates_truncated: false, ai_status: "not_needed",
    ai_calls: 0, ai_dropped: 0, ai_skipped_lines: 0, model: null, text_pages: 0, scan_pages: 4, scan_state: "reading",
  };
}

export const mockScans = {
  upload,
  pagePicture: (_documentId: string, page: number): string => picture(`Sample scanned page ${page}`, 800),
  placePicture(db: MockManualDb, machineId: string, id: string): string {
    const r = (db.parts[machineId] ?? []).find((x) => x.id === id);
    if (!r?.from_scan) throw notFound();
    return picture(r.quote ?? "", 48);
  },
  addPart(db: MockManualDb, machineId: string, documentId: string, body: HandPart): void {
    const rows = (db.parts[machineId] ??= []);
    if (rows.some((r) => r.document_id === documentId && r.page === body.page && r.part_number === body.part_number && r.status !== "rejected")) {
      throw new ApiError("HTTP_409", "That part from that page is already here: confirm or reject it in the list", 409, null);
    }
    rows.push(row(`${machineId}-hand-${rows.length}`, body.page, 1, {
      document_id: documentId, origin: "hand", label: "Added by hand", status: "confirmed", part_number: body.part_number,
      catalog_number: body.part_number, description: body.description ?? null, quantity: body.quantity ?? null,
      manufacturer: fullManufacturer(body.manufacturer), quote: `Added by hand from page ${body.page}: ${body.part_number}`, confidence: 1,
    }));
    recount(db, machineId);
  },
  addFault(_documentId: string, body: HandFault): void {
    if (!body.meaning && !body.cause && !body.remedy) throw new ApiError("HTTP_422", "Type the meaning, the cause or the remedy from the manual", 422, null);
  },
};
