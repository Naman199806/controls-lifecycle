/** Pure helpers for the review queue (no React, no network) so they can be unit tested. */
import type { ReviewItem } from "../../lib/types";

export type ReviewKind = "lifecycle" | "asset" | "manual_part" | "fault_code" | "other";
export type KindFilter = "all" | "lifecycle" | "asset" | "manual_part" | "fault_code";

export const KIND_FILTERS: { key: KindFilter; label: string }[] = [
  { key: "all", label: "All" },
  { key: "lifecycle", label: "Lifecycle" },
  { key: "asset", label: "Assets" },
  { key: "manual_part", label: "Manual parts" },
  { key: "fault_code", label: "Fault codes" },
];

export const KIND_LABEL: Record<ReviewKind, string> = {
  lifecycle: "Lifecycle", asset: "Asset", manual_part: "Manual part", fault_code: "Fault code", other: "Other",
};

const PAIRS: Record<string, ReviewKind> = {
  "web_page/lifecycle_record": "lifecycle",
  "asset_register/machine": "asset",
  "manual_pdf/machine_spare_part": "manual_part",
  "manual_pdf/fault_code": "fault_code",
};

/** The API sends `kind`; older responses are mapped from (source_kind, target_table). */
export function kindOf(item: ReviewItem): ReviewKind {
  return (item.kind as ReviewKind | undefined) ?? PAIRS[`${item.source_kind}/${item.target_table}`] ?? "other";
}

type Payload = {
  manufacturer?: string | null;
  model?: string | null;
  category?: string | null;
  external_id?: string;
  machine_id?: string;
  part_number?: string;
  description?: string | null;
  quantity?: number | null;
  page?: number | null;
  line?: number | null;
  warnings?: string[];
  notes?: string | null;
  catalog_number?: string;
  lifecycle_status?: string;
  status_date?: string;
  successor_catalog_numbers?: string[];
  source_url?: string;
  supporting_quote?: string;
  reasons?: string[];
  code?: string | null;
  meaning?: string | null;
};

export function payloadOf(item: ReviewItem): Payload {
  return (item.payload ?? {}) as Payload;
}

export type Corrections = { manufacturer?: string };

/** Required fields still empty after the reviewer's corrections (the API checks the same list). */
export function missingAfter(item: ReviewItem, fix: Corrections = {}): string[] {
  return (item.missing_fields ?? []).filter((f) => !(f === "manufacturer" && fix.manufacturer?.trim()));
}

/** Confirm is only for verified, complete proposals still waiting for a decision; the API enforces the same gate. */
export function confirmBlock(item: ReviewItem, fix: Corrections = {}): string | null {
  if (item.status !== "proposed") return `This proposal is already ${item.status}.`;
  if (kindOf(item) === "other") return "This kind of proposal is reviewed on its own page. It can only be rejected here.";
  if (!item.verified) {
    const reasons = item.reasons?.length ? item.reasons : payloadOf(item).reasons ?? [];
    return `Failed verification${reasons.length ? `: ${reasons.join("; ")}` : ""}. It can only be rejected.`;
  }
  const missing = missingAfter(item, fix);
  if (missing.includes("manufacturer") && missing.length === 1) return "Name the manufacturer before confirming: the source does not.";
  if (missing.length) return `Missing ${missing.map((f) => f.replace(/_/g, " ")).join(", ")}. It can only be rejected.`;
  return null;
}

/** Short name of what is proposed: catalog number, asset id or part number. */
export function itemTitle(item: ReviewItem): string {
  const p = payloadOf(item);
  switch (kindOf(item)) {
    case "lifecycle": return p.catalog_number ?? item.id;
    case "asset": return p.external_id ?? item.id;
    case "manual_part": return p.part_number ?? item.id;
    case "fault_code": return p.code ?? item.id;
    default: return item.id;
  }
}

/** One line under the title: the proposed values or the manual's description and page. */
export function itemSubtitle(item: ReviewItem): string | null {
  const p = payloadOf(item);
  switch (kindOf(item)) {
    case "lifecycle": return p.manufacturer ?? null;
    case "asset": {
      const what = [p.manufacturer, p.model].filter(Boolean).join(" ") || "Manufacturer unknown";
      return p.category ? `${what} · ${p.category.replace(/_/g, " ")}` : what;
    }
    case "manual_part": {
      const page = p.page ? `page ${p.page}` : null;
      return [p.description, page].filter(Boolean).join(" · ") || null;
    }
    case "fault_code": {
      const page = p.page ? `page ${p.page}` : null;
      return [p.meaning, page].filter(Boolean).join(" · ") || null;
    }
    default: return `${item.source_kind} → ${item.target_table}`;
  }
}

const textSpan = (item: ReviewItem) => item.evidence.find((e) => e.kind === "text_span" && e.excerpt);

/** The asset register row the proposal read: file, 1-based row and the row text. */
export function assetEvidence(item: ReviewItem): { file: string | null; row: number | null; text: string | null } {
  const e = textSpan(item);
  const loc = (e?.locator ?? {}) as { file?: unknown; row?: unknown };
  return {
    file: typeof loc.file === "string" ? loc.file : null,
    row: typeof loc.row === "number" ? loc.row : null,
    text: e?.excerpt ?? null,
  };
}

/** The manual page and the exact line the part row came from. */
export function manualEvidence(item: ReviewItem): { page: number | null; line: number | null; quote: string | null; documentId: string | null; machineId: string | null } {
  const p = payloadOf(item);
  const e = textSpan(item);
  const loc = (e?.locator ?? {}) as { page?: unknown; line?: unknown; document_id?: unknown };
  return {
    page: typeof loc.page === "number" ? loc.page : p.page ?? null,
    line: typeof loc.line === "number" ? loc.line : p.line ?? null,
    quote: e?.excerpt ?? null,
    documentId: typeof loc.document_id === "string" ? loc.document_id : null,
    machineId: p.machine_id ?? null,
  };
}

/** For a value read from a scanned page: the picture of the place and whether it was hard to read. */
export function scanEvidence(item: ReviewItem): { picture: string | null; hardToRead: boolean } | null {
  const p = item.payload as { from_scan?: boolean; ocr_confidence?: number };
  if (!p.from_scan) return null;
  const png = (item.evidence.find((e) => e.kind === "image_region")?.locator as { png?: unknown } | undefined)?.png;
  return {
    picture: typeof png === "string" && /^[A-Za-z0-9+/=]+$/.test(png) ? `data:image/png;base64,${png}` : null,
    hardToRead: typeof p.ocr_confidence === "number" && p.ocr_confidence < 0.8,
  };
}

export function canReject(item: ReviewItem): boolean {
  return item.status === "proposed";
}

/** Only http(s) URLs become links; anything else (javascript:, data:) is shown as text. */
export function safeHttpUrl(raw: string | null | undefined): string | null {
  if (!raw) return null;
  try {
    const u = new URL(raw);
    return u.protocol === "http:" || u.protocol === "https:" ? u.href : null;
  } catch {
    return null;
  }
}

export function sourceUrl(item: ReviewItem): string | null {
  const p = payloadOf(item).source_url;
  if (p) return p;
  const ev = item.evidence.find((e) => typeof e.locator?.url === "string");
  return (ev?.locator.url as string | undefined) ?? null;
}

export function supportingQuote(item: ReviewItem): string | null {
  return payloadOf(item).supporting_quote ?? item.evidence.find((e) => e.kind === "text_span" && e.excerpt)?.excerpt ?? null;
}

/** Words in the evidence that back the proposal (catalog number and status; asset id and model; part number). */
export function quoteTerms(item: ReviewItem): string[] {
  const p = payloadOf(item);
  const kind = kindOf(item);
  if (kind === "asset") return [p.external_id, p.model?.replace(/\s+/g, "")].filter((t): t is string => !!t?.trim());
  if (kind === "manual_part") return [p.part_number].filter((t): t is string => !!t?.trim());
  if (kind === "fault_code") return [p.code].filter((t): t is string => !!t?.trim());
  const terms: string[] = [];
  if (p.catalog_number) terms.push(p.catalog_number);
  if (p.lifecycle_status) terms.push(p.lifecycle_status.replace(/_/g, " "));
  for (const s of p.successor_catalog_numbers ?? []) terms.push(s);
  return terms.filter((t) => t.trim().length > 0);
}

export type Segment = { text: string; hit: boolean };

/** Splits `text` into plain and highlighted runs (case-insensitive, longest term wins). */
export function highlightSegments(text: string, terms: string[]): Segment[] {
  const clean = [...new Set(terms.map((t) => t.trim()).filter(Boolean))].sort((a, b) => b.length - a.length);
  if (!clean.length || !text) return text ? [{ text, hit: false }] : [];
  const re = new RegExp(`(${clean.map((t) => t.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join("|")})`, "gi");
  const out: Segment[] = [];
  let last = 0;
  for (const m of text.matchAll(re)) {
    const i = m.index ?? 0;
    if (i > last) out.push({ text: text.slice(last, i), hit: false });
    out.push({ text: m[0], hit: true });
    last = i + m[0].length;
  }
  if (last < text.length) out.push({ text: text.slice(last), hit: false });
  return out;
}

export function confidenceLabel(c: number): { pct: string; level: "high" | "medium" | "low" } {
  const pct = `${Math.round(Math.max(0, Math.min(1, c)) * 100)}%`;
  return { pct, level: c >= 0.8 ? "high" : c >= 0.5 ? "medium" : "low" };
}

/** Optimistic removal: returns the list without `id` and a rollback that puts it back at its old place. */
export function removeOptimistic(items: ReviewItem[], id: string): { next: ReviewItem[]; rollback: (current: ReviewItem[]) => ReviewItem[] } {
  const index = items.findIndex((x) => x.id === id);
  if (index < 0) return { next: items, rollback: (c) => c };
  const removed = items[index];
  return {
    next: items.filter((x) => x.id !== id),
    rollback: (current) => {
      if (current.some((x) => x.id === id)) return current;
      const copy = [...current];
      copy.splice(Math.min(index, copy.length), 0, removed);
      return copy;
    },
  };
}

/** Compact age for the queue list ("45m", "5h", "6d"). Empty for a bad timestamp. */
export function ageLabel(iso: string, now = Date.now()): string {
  const t = Date.parse(iso);
  if (Number.isNaN(t)) return "";
  const mins = Math.floor((now - t) / 60000);
  if (mins < 1) return "just now";
  if (mins < 60) return `${mins}m`;
  if (mins < 1440) return `${Math.floor(mins / 60)}h`;
  return `${Math.floor(mins / 1440)}d`;
}

/** Host of the source page, only when it is a safe http(s) link. */
export function sourceDomain(item: ReviewItem): string | null {
  const href = safeHttpUrl(sourceUrl(item));
  return href ? new URL(href).hostname : null;
}

/** j/k movement through the list: clamps at the ends, starts at the top when nothing is selected. */
export function moveSelection(ids: string[], current: string | null, step: 1 | -1): string | null {
  if (!ids.length) return null;
  const i = current ? ids.indexOf(current) : -1;
  if (i < 0) return ids[0];
  return ids[Math.max(0, Math.min(ids.length - 1, i + step))];
}

/** After deciding `id`, select the next item (or the previous one at the end) so the reviewer keeps their place. */
export function nextAfterRemoval(ids: string[], id: string): string | null {
  const i = ids.indexOf(id);
  if (i < 0) return ids[0] ?? null;
  return ids[i + 1] ?? ids[i - 1] ?? null;
}

/** Keyboard shortcuts must not fire while the user types a reject reason. */
export function isTypingTarget(el: { tagName?: string; isContentEditable?: boolean } | null): boolean {
  if (!el) return false;
  if (el.isContentEditable) return true;
  return ["INPUT", "TEXTAREA", "SELECT"].includes((el.tagName ?? "").toUpperCase());
}
