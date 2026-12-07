/** Offline review queue: synthetic lifecycle proposals, same shapes and gates as the API. */
import { ApiError } from "../../lib/api/client";
import type { ConfirmResult, ReviewItem } from "../../lib/types";

const ev = (id: string, url: string, quote?: string) => [
  ...(quote ? [{ id: `${id}-q`, kind: "text_span", locator: { url }, excerpt: quote }] : []),
  { id: `${id}-u`, kind: "url", locator: { url }, excerpt: null },
];

function item(id: string, confidence: number, verified: boolean, payload: Record<string, unknown>, created: string): ReviewItem {
  const url = payload.source_url as string;
  return {
    id, source_kind: "web_page", target_table: "lifecycle_record", target_id: null, status: "proposed",
    confidence, model: "fake-llm", payload: { status: verified ? "proposed" : "rejected", verified, ...payload },
    evidence: ev(id, url, payload.supporting_quote as string | undefined), verified,
    created_at: created, reviewed_by: null, reviewed_at: null, review_reason: null,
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
  ];
}

export type MockReviewDb = { items: ReviewItem[] };

const invalid = (msg: string) => new ApiError("STORE_INVALID_TRANSITION", msg, 409, null);

export const mockReview = {
  pending: (db: MockReviewDb) => db.items.filter((x) => x.status === "proposed"),
  confirm(db: MockReviewDb, id: string, who = "mock-user"): ConfirmResult {
    const x = db.items.find((i) => i.id === id);
    if (!x) throw new ApiError("NOT_FOUND", "Proposal not found", 404, null);
    if (x.status !== "proposed") throw invalid(`proposal is ${x.status}, not proposed`);
    if (!x.verified) throw invalid("proposal failed verification and can only be rejected");
    Object.assign(x, { status: "confirmed", reviewed_by: who, reviewed_at: new Date().toISOString(), target_id: `lc-${id}` });
    return { item: x, lifecycle_record_id: `lc-${id}`, successor_link_ids: [], source_url: String(x.payload.source_url), confirmed_by: who };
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
