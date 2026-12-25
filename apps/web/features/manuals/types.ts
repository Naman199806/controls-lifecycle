/** Shapes of the manuals API (services/api/src/api/routes/manuals.py).
 *  Hand-mirrored until api.main registers the router and contracts/openapi.json carries them
 *  (see PR integration notes); then these become aliases of the generated schema types. */

export type ManualPartStatus = "proposed" | "confirmed" | "rejected";
export type ManualPartOrigin = "rule" | "ai" | "hand";

export interface Manual {
  document_id: string;
  filename: string | null;
  size_bytes: number | null;
  created_at: string;
  proposed: number;
  confirmed: number;
  rejected: number;
  /** Pages in the file, and how many of them have text; null for uploads from before brief 332. */
  page_count?: number | null;
  text_pages?: number | null;
  /** Pages that are only pictures, and how far OCR has read them. */
  scan_pages?: number;
  scan_done?: number;
  scan_failed?: number;
  scan_state?: "none" | "reading" | "done" | "unavailable" | string;
  scan_stalled?: boolean;
  codes_found?: number;
  /** Scanned pages that look like a table but gave no rows, and why. */
  unread_tables?: { page: number; reason: "coarse" | "tilted" | "handwriting" | "unclear" | string }[];
}

export interface ManualPart {
  id: string;
  status: ManualPartStatus | string;
  origin: ManualPartOrigin;
  label: string;
  part_number: string;
  catalog_number: string | null;
  series: string | null;
  description: string | null;
  quantity: number | null;
  manufacturer: string | null;
  document_id: string | null;
  page: number;
  line: number | null;
  quote: string | null;
  confidence: number;
  model: string | null;
  catalog_part_id: string | null;
  reviewed_at?: string | null;
  review_reason?: string | null;
  created_at?: string | null;
  from_scan?: boolean;
  ocr_confidence?: number | null;
  low_confidence?: boolean;
}

export interface ManualPartPage { items: ManualPart[]; next_cursor: string | null }
export interface ManualList { items: Manual[] }

export interface ManualPageText { document_id: string; page: number; page_count: number; lines: string[]; scanned?: boolean }

export interface HandPart { page: number; part_number: string; manufacturer: string; description?: string; quantity?: number }
export interface HandFault { page: number; code: string; meaning?: string; cause?: string; remedy?: string }

/** The extract_manual_parts job result (worker/jobs_manuals.py). */
export interface ManualJobResult {
  text_pages?: number;
  scan_pages?: number;
  scan_state?: string;
  document_id: string;
  machine_id: string;
  filename: string;
  pages_read: number;
  page_count: number;
  truncated: boolean;
  active_content: string[];
  tables: number;
  rule_rows: number;
  ai_rows: number;
  duplicates: number;
  candidates: number;
  candidates_truncated: boolean;
  ai_status: "used" | "not_needed" | "not_configured" | "ai_off" | "failed";
  ai_calls: number;
  ai_dropped: number;
  ai_skipped_lines: number;
  model: string | null;
}
