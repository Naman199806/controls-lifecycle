/** Offline manuals: a synthetic OEM manual for the demo "Cap press" (no PLC files), same shapes and
 *  gates as the API. All part numbers and text are made up or public catalog numbers. */
import { ApiError } from "../../lib/api/client";
import type { HandFault, HandPart, Manual, ManualJobResult, ManualPageText, ManualPart } from "./types";
import { AI_LABEL, RULE_LABEL, SCAN_LABEL } from "./logic";
import { DEMO_FAULT } from "../demo/line";

const DOC = "doc-manual-cp200";
const H = "Item         Part No.                         Description                                 Qty        Mfr";

export const MOCK_PAGES: Record<number, string[]> = {
  1: ["CP-200 Cap Press", "Operating and maintenance manual", "Revision C"],
  7: ["8 Recommended spare parts", H,
    "1            1756-L61/B                       ControlLogix controller                     1          Allen-Bradley",
    "2            1756-IB16                        Digital input module 16 pt                  2          Rockwell",
    "3            6ES7 315-2AH14-0AB0              CPU 315-2 DP                                1          Siemens AG",
    "4            CP-200-GRP-01                    Gripper finger set                          4 pcs"],
  8: [H,
    "5            FX3U-32M                         Compact PLC base unit                       1          Mitsubishi",
    "6            LS-4471                          Limit switch, roller lever                  2",
    "Use only original spare parts."],
  12: ["9 Wear parts",
    "Replace the drive belt (order no. BLT-5521-A, 1 pc) every 2000 hours.",
    "The light curtain receiver uses part SICK C4P-EA06030A00 as spare."],
  // Brief 144: the fault table that troubleshoot answers cite ("CP-200 manual.pdf p.14"), so the cited page opens.
  14: ["14 Fault codes", "Code    Meaning                        Cause                                                       Remedy",
    DEMO_FAULT.quote],
};

function row(id: string, page: number, line: number, p: Partial<ManualPart>): ManualPart {
  const origin = p.origin ?? "rule";
  return {
    id, status: "proposed", origin, label: origin === "ai" ? AI_LABEL : RULE_LABEL, part_number: "",
    catalog_number: null, series: null, description: null, quantity: null, manufacturer: null, document_id: DOC,
    page, line, quote: MOCK_PAGES[page]?.[line - 1] ?? null, confidence: origin === "ai" ? 0.8 : 0.95,
    model: origin === "ai" ? "fake-llm" : null, catalog_part_id: null, created_at: "2026-12-07T14:02:00Z", ...p,
  };
}

export function seedParts(): ManualPart[] {
  return [
    row("mp-1", 7, 3, { part_number: "1756-L61/B", catalog_number: "1756-L61", series: "B", description: "ControlLogix controller",
      quantity: 1, manufacturer: "Rockwell Automation", status: "confirmed", catalog_part_id: "cp-1756-l61", reviewed_at: "2026-12-07T14:10:00Z" }),
    row("mp-2", 7, 4, { part_number: "1756-IB16", catalog_number: "1756-IB16", description: "Digital input module 16 pt", quantity: 2, manufacturer: "Rockwell Automation" }),
    row("mp-3", 7, 5, { part_number: "6ES7 315-2AH14-0AB0", catalog_number: "6ES7315-2AH14-0AB0", description: "CPU 315-2 DP", quantity: 1, manufacturer: "Siemens" }),
    row("mp-4", 7, 6, { part_number: "CP-200-GRP-01", catalog_number: "CP-200-GRP-01", description: "Gripper finger set", quantity: 4 }),
    row("mp-5", 8, 2, { part_number: "FX3U-32M", catalog_number: "FX3U-32M", description: "Compact PLC base unit", quantity: 1,
      manufacturer: "Mitsubishi Electric", status: "confirmed", catalog_part_id: "cp-fx3u", reviewed_at: "2026-12-07T14:11:00Z" }),
    row("mp-6", 8, 3, { part_number: "LS-4471", catalog_number: "LS-4471", description: "Limit switch, roller lever", quantity: 2 }),
    row("mp-7", 12, 2, { origin: "ai", part_number: "BLT-5521-A", catalog_number: "BLT-5521-A", description: "Drive belt", quantity: 1, confidence: 0.8 }),
    row("mp-8", 12, 3, { origin: "ai", part_number: "C4P-EA06030A00", catalog_number: "C4P-EA06030A00", description: "Light curtain receiver",
      manufacturer: "SICK", confidence: 0.86 }),
  ];
}

export interface MockManualDb { manuals: Record<string, Manual[]>; parts: Record<string, ManualPart[]> }

/** Only the Cap press has a manual in the demo; other machines start empty. */
export function seedManualDb(): MockManualDb {
  const parts = seedParts();
  return {
    manuals: { "mach-press": [{ document_id: DOC, filename: "CP-200 maintenance manual.pdf", size_bytes: 2_480_000,
      created_at: "2026-12-07T14:02:00Z", proposed: 6, confirmed: 2, rejected: 0 }] },
    parts: { "mach-press": parts },
  };
}

const SCAN_DOC = "doc-sample-scan";

/** A drawn stand-in for a picture of a scanned page or of one line on it. */
function picture(text: string, height: number): string {
  const safe = text.replace(/[<>&]/g, " ");
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="640" height="${height}"><rect width="100%" height="100%" fill="white"/><text x="12" y="${Math.round(height / 2)}" font-family="monospace" font-size="16">${safe}</text></svg>`;
  return `data:image/svg+xml;charset=utf-8,${encodeURIComponent(svg)}`;
}

/** A sample manual that is only pictures: its rows are "read from a scan", one of them hard to read. */
function uploadScan(db: MockManualDb, machineId: string, filename: string, size: number): ManualJobResult {
  const scanned = (id: string, line: number, sure: number, p: Partial<ManualPart>) => row(`${machineId}-${id}`, 2, line, {
    document_id: SCAN_DOC, from_scan: true, ocr_confidence: sure, low_confidence: sure < 0.8, confidence: sure,
    label: SCAN_LABEL, ...p,
  });
  db.parts[machineId] = [...(db.parts[machineId] ?? []).filter((r) => r.document_id !== SCAN_DOC),
    scanned("scan-1", 3, 0.96, { part_number: "1756-IB16", quantity: 2, manufacturer: "Rockwell Automation", description: "Digital input module", quote: "1   1756-IB16   Digital input module   2   Rockwell" }),
    scanned("scan-2", 4, 0.42, { part_number: "BLT-5521-A", quantity: 1, description: "Drive belt", quote: "2   BLT-5521-A   Drive belt   1" })];
  db.manuals[machineId] = [...(db.manuals[machineId] ?? []).filter((m) => m.document_id !== SCAN_DOC),
    { document_id: SCAN_DOC, filename, size_bytes: size, created_at: new Date().toISOString(), proposed: 2, confirmed: 0,
      rejected: 0, page_count: 4, text_pages: 0, scan_pages: 4, scan_done: 4, scan_failed: 0, scan_state: "done" }];
  return {
    document_id: SCAN_DOC, machine_id: machineId, filename, pages_read: 4, page_count: 4, truncated: false, active_content: [],
    tables: 0, rule_rows: 0, ai_rows: 0, duplicates: 0, candidates: 0, candidates_truncated: false, ai_status: "not_needed",
    ai_calls: 0, ai_dropped: 0, ai_skipped_lines: 0, model: null, text_pages: 0, scan_pages: 4, scan_state: "reading",
  };
}

const invalid = (msg: string) => new ApiError("STORE_INVALID_TRANSITION", msg, 409, null);
const notFound = () => new ApiError("STORE_NOT_FOUND", "Manual part not found", 404, null);

function recount(db: MockManualDb, machineId: string) {
  const rows = db.parts[machineId] ?? [];
  for (const m of db.manuals[machineId] ?? []) {
    const mine = rows.filter((r) => r.document_id === m.document_id);
    m.proposed = mine.filter((r) => r.status === "proposed").length;
    m.confirmed = mine.filter((r) => r.status === "confirmed").length;
    m.rejected = mine.filter((r) => r.status === "rejected").length;
  }
}

const ALIASES: Record<string, string> = {
  rockwell: "Rockwell Automation", allenbradley: "Rockwell Automation", ab: "Rockwell Automation",
  siemens: "Siemens", siemensag: "Siemens", mitsubishi: "Mitsubishi Electric", sick: "SICK",
};
export const fullManufacturer = (s: string) => ALIASES[s.toLowerCase().replace(/[^a-z0-9]/g, "")] ?? s.trim().replace(/\s+/g, " ");

export const mockManuals = {
  list: (db: MockManualDb, machineId: string): Manual[] => db.manuals[machineId] ?? [],
  parts: (db: MockManualDb, machineId: string): ManualPart[] => db.parts[machineId] ?? [],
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
  page(documentId: string, page: number): ManualPageText {
    if (documentId === SCAN_DOC && page >= 1 && page <= 4) return { document_id: documentId, page, page_count: 4, lines: [], scanned: true };
    const lines = MOCK_PAGES[page];
    if (!lines) throw new ApiError("HTTP_404", "Page not found in this manual", 404, null);
    return { document_id: documentId, page, page_count: 14, lines };
  },
  confirm(db: MockManualDb, machineId: string, id: string, manufacturer?: string): ManualPart {
    const r = (db.parts[machineId] ?? []).find((x) => x.id === id);
    if (!r) throw notFound();
    if (r.status !== "proposed") throw invalid(`row is ${r.status}, not proposed`);
    const mfr = r.manufacturer ?? (manufacturer?.trim() ? fullManufacturer(manufacturer) : null);
    if (!mfr) throw new ApiError("HTTP_422", "Name the manufacturer: the manual does not", 422, null);
    Object.assign(r, { status: "confirmed", manufacturer: mfr, catalog_part_id: `cp-${id}`, reviewed_at: new Date().toISOString() });
    recount(db, machineId);
    return r;
  },
  reject(db: MockManualDb, machineId: string, id: string, reason: string): ManualPart {
    const r = (db.parts[machineId] ?? []).find((x) => x.id === id);
    if (!r) throw notFound();
    if (r.status !== "proposed") throw invalid(`row is ${r.status}, not proposed`);
    Object.assign(r, { status: "rejected", review_reason: reason, reviewed_at: new Date().toISOString() });
    recount(db, machineId);
    return r;
  },
  /** Offline upload: the demo manual's rows are added once per machine (same dedupe as the worker). */
  upload(db: MockManualDb, machineId: string, filename: string, size: number): ManualJobResult {
    if (/scan/i.test(filename)) return uploadScan(db, machineId, filename, size);
    const had = (db.parts[machineId] ?? []).length > 0;
    if (!had) {
      db.parts[machineId] = seedParts().map((r) => ({ ...r, status: "proposed", catalog_part_id: null,
        reviewed_at: null, id: `${machineId}-${r.id}` }));
      db.manuals[machineId] = [{ document_id: DOC, filename, size_bytes: size, created_at: new Date().toISOString(), proposed: 0, confirmed: 0, rejected: 0 }];
      recount(db, machineId);
    }
    return {
      document_id: DOC, machine_id: machineId, filename, pages_read: 14, page_count: 14, truncated: false, active_content: [],
      tables: 2, rule_rows: had ? 0 : 6, ai_rows: had ? 0 : 2, duplicates: had ? 8 : 0, candidates: 2, candidates_truncated: false,
      ai_status: "used", ai_calls: 1, ai_dropped: had ? 0 : 1, ai_skipped_lines: 0, model: "fake-llm",
    };
  },
};
