/** Offline review queue: synthetic proposals of every kind, same shapes and gates as the API. */
import { ApiError } from "../../lib/api/client";
import type { ConfirmResult, ReviewItem } from "../../lib/types";
import { kindOf, missingAfter, type Corrections, type KindFilter } from "./logic";

const AI_LABEL = "AI suggestion · needs review";
const RULE_LABEL = "Read from parts table · needs review";

const ev = (id: string, url: string, quote?: string) => [
  ...(quote ? [{ id: `${id}-q`, kind: "text_span", locator: { url }, excerpt: quote }] : []),
  { id: `${id}-u`, kind: "url", locator: { url }, excerpt: null },
];

function base(id: string, kind: ReviewItem["kind"], source_kind: string, target_table: string, created: string): ReviewItem {
  return {
    id, kind, source_kind, target_table, target_id: null, status: "proposed", origin: "ai", label: AI_LABEL,
    confidence: 0.8, model: "fake-llm", payload: {}, evidence: [], verified: true, reasons: [], missing_fields: [],
    created_at: created, reviewed_by: null, reviewed_at: null, review_reason: null,
  };
}

function item(id: string, confidence: number, verified: boolean, payload: Record<string, unknown>, created: string): ReviewItem {
  const url = payload.source_url as string;
  return {
    ...base(id, "lifecycle", "web_page", "lifecycle_record", created), confidence,
    payload: { status: verified ? "proposed" : "rejected", verified, ...payload },
    evidence: ev(id, url, payload.supporting_quote as string | undefined), verified,
    reasons: verified ? [] : (payload.reasons as string[] | undefined) ?? [],
  };
}

function assetItem(id: string, confidence: number, payload: Record<string, unknown>, row: number, text: string | null, created: string): ReviewItem {
  const missing = payload.manufacturer ? [] : ["manufacturer"];
  return {
    ...base(id, "asset", "asset_register", "machine", created), confidence,
    payload: { kind: "asset_normalize", status: "proposed", machine_id: `m-${id}`, import_id: "imp-0001", warnings: [], notes: null, ...payload },
    evidence: text ? [{ id: `${id}-t`, kind: "text_span", locator: { file: "assets-bedford.csv", row, external_id: payload.external_id }, excerpt: text }] : [],
    verified: !!text, reasons: text ? [] : ["no asset register row text on file"], missing_fields: missing,
  };
}

function manualItem(id: string, origin: "ai" | "rule", payload: Record<string, unknown>, quote: string, created: string): ReviewItem {
  const page = payload.page as number;
  const line = payload.line as number;
  return {
    ...base(id, "manual_part", "manual_pdf", "machine_spare_part", created),
    origin, label: origin === "ai" ? AI_LABEL : RULE_LABEL, confidence: origin === "ai" ? 0.72 : 0.95,
    model: origin === "ai" ? "fake-llm" : null,
    payload: { origin, machine_id: "m-press-200", quantity: 1, series: null, ...payload },
    evidence: [{ id: `${id}-t`, kind: "text_span", locator: { document_id: "doc-sp200", page, line }, excerpt: quote }],
    missing_fields: payload.manufacturer ? [] : ["manufacturer"],
  };
}

export function seedReview(): ReviewItem[] {
  return [
    item("rv-0001", 0.93, true, {
      manufacturer: "Rockwell Automation", catalog_number: "1756-L61", lifecycle_status: "discontinued",
      status_date: "2025-06-30", successor_catalog_numbers: ["1756-L81E"],
      source_url: "https://example.com/lifecycle/1756-l61",
      supporting_quote: "The 1756-L61 controller is discontinued; the recommended replacement is the 1756-L81E.",
    }, "2026-12-01T09:12:00Z"),
    item("rv-0002", 0.81, true, {
      manufacturer: "Siemens", catalog_number: "6ES7 315-2AH14-0AB0", lifecycle_status: "end_of_life",
      successor_catalog_numbers: [], source_url: "https://example.com/pm/6es7315",
      supporting_quote: "Product 6ES7 315-2AH14-0AB0 has reached end of life and is no longer available for new orders.",
    }, "2026-12-02T14:40:00Z"),
    item("rv-0003", 0.62, true, {
      manufacturer: "Mitsubishi Electric", catalog_number: "Q03UDECPU", lifecycle_status: "active_mature",
      source_url: "https://example.com/plc/q03udecpu",
      supporting_quote: "Q03UDECPU remains available; status active mature, plan migration to the iQ-R series.",
    }, "2026-12-03T08:05:00Z"),
    item("rv-0004", 0.41, false, {
      manufacturer: "Rockwell Automation", catalog_number: "1769-L32E", lifecycle_status: "discontinued",
      source_url: "https://example.com/lifecycle/1769",
      supporting_quote: "CompactLogix controllers in this family are being phased out.",
      reasons: ["supporting quote not found verbatim in source page", "catalog number not near the quote"],
    }, "2026-12-04T16:22:00Z"),
    assetItem("rv-0005", 0.86, {
      external_id: "PMP-0042", manufacturer: "Atlas Copco", model: "GA 37", category: "compressor",
      notes: "Maker and model read from the description.",
    }, 12, "PMP-0042 | AIR COMPRESSOR ATLAS GA37 | Utilities | crit A", "2026-12-05T07:30:00Z"),
    assetItem("rv-0006", 0.48, {
      external_id: "VIS-0007", manufacturer: null, model: "IV3-500CA", category: "vision_system",
      warnings: ["manufacturer not named in the row"],
    }, 31, "VIS-0007 | IV3-500CA SENSOR STN4 | QC lab", "2026-12-05T07:31:00Z"),
    assetItem("rv-0007", 0.3, { external_id: "MIX-0100", manufacturer: "Unknown Co", model: null, category: "other" },
      44, null, "2026-12-05T07:32:00Z"),
    manualItem("rv-0008", "rule", {
      part_number: "1756-IB16", catalog_number: "1756-IB16", description: "Digital input module 16 pt",
      quantity: 2, manufacturer: "Rockwell Automation", page: 2, line: 4,
    }, "2   1756-IB16   Digital input module 16 pt   2   Rockwell", "2026-12-06T10:02:00Z"),
    manualItem("rv-0009", "ai", {
      part_number: "LS-4471", catalog_number: "LS-4471", description: "Door limit switch", manufacturer: null, page: 7, line: 14,
    }, "14  LS-4471  Door limit switch, guard interlock  1 pc", "2026-12-06T10:03:00Z"),
  ];
}

export type MockReviewDb = { items: ReviewItem[] };
export type MockCounts = { all: number; lifecycle: number; asset: number; manual_part: number; fault_code: number };

const invalid = (msg: string) => new ApiError("STORE_INVALID_TRANSITION", msg, 409, null);
const reviewable = (x: ReviewItem) => kindOf(x) !== "other";

export const mockReview = {
  pending: (db: MockReviewDb, kind: KindFilter = "all") =>
    db.items.filter((x) => x.status === "proposed" && reviewable(x) && (kind === "all" || kindOf(x) === kind)),
  counts(db: MockReviewDb): MockCounts {
    const out = { all: 0, lifecycle: 0, asset: 0, manual_part: 0, fault_code: 0 };
    for (const x of mockReview.pending(db)) {
      out.all += 1;
      out[kindOf(x) as "lifecycle" | "asset" | "manual_part" | "fault_code"] += 1;
    }
    return out;
  },
  confirm(db: MockReviewDb, id: string, fix: Corrections = {}, who = "mock-user"): ConfirmResult {
    const x = db.items.find((i) => i.id === id);
    if (!x) throw new ApiError("NOT_FOUND", "Proposal not found", 404, null);
    if (x.status !== "proposed") throw invalid(`proposal is ${x.status}, not proposed`);
    const kind = kindOf(x);
    if (!x.verified) throw invalid("proposal failed verification and can only be rejected");
    if (kind === "lifecycle" && fix.manufacturer) throw new ApiError("VALIDATION_ERROR", "lifecycle proposals are confirmed as proposed", 422, null);
    const missing = missingAfter(x, fix);
    if (missing.length) throw invalid(`proposal is missing required fields: ${missing.join(", ")}`);
    const target = `${kind === "lifecycle" ? "lc" : kind === "asset" ? "m" : "cp"}-${id}`;
    const machine = kind === "lifecycle" ? null : String(x.payload.machine_id);
    Object.assign(x, { status: "confirmed", reviewed_by: who, reviewed_at: new Date().toISOString(), target_id: kind === "asset" ? machine : target });
    return {
      item: x, kind, target_id: x.target_id!, confirmed_by: who,
      lifecycle_record_id: kind === "lifecycle" ? target : null, successor_link_ids: [],
      source_url: kind === "lifecycle" ? String(x.payload.source_url) : null,
      machine_id: machine, catalog_part_id: kind === "manual_part" ? target : null,
    };
  },
  reject(db: MockReviewDb, id: string, reason: string, who = "mock-user"): ReviewItem {
    const x = db.items.find((i) => i.id === id);
    if (!x) throw new ApiError("NOT_FOUND", "Proposal not found", 404, null);
    if (x.status !== "proposed") throw invalid(`proposal is ${x.status}, not proposed`);
    if (!reason.trim()) throw new ApiError("VALIDATION_ERROR", "A reason is required", 422, null);
    Object.assign(x, { status: "rejected", reviewed_by: who, reviewed_at: new Date().toISOString(), review_reason: reason.trim() });
    return x;
  },
};
