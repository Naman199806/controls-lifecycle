/** Pure helpers for the review queue (no React, no network) so they can be unit tested. */
import type { ReviewItem } from "../../lib/types";

type Payload = {
  manufacturer?: string;
  catalog_number?: string;
  lifecycle_status?: string;
  status_date?: string;
  successor_catalog_numbers?: string[];
  source_url?: string;
  supporting_quote?: string;
  reasons?: string[];
};

export function payloadOf(item: ReviewItem): Payload {
  return (item.payload ?? {}) as Payload;
}

/** Confirm is only for verified proposals still waiting for a decision; the API enforces the same gate. */
export function confirmBlock(item: ReviewItem): string | null {
  if (item.status !== "proposed") return `This proposal is already ${item.status}.`;
  if (!item.verified) {
    const reasons = payloadOf(item).reasons ?? [];
    return `Failed verification${reasons.length ? `: ${reasons.join("; ")}` : ""}. It can only be rejected.`;
  }
  return null;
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

/** Words in the quote that back the proposal: the catalog number and the lifecycle status. */
export function quoteTerms(item: ReviewItem): string[] {
  const p = payloadOf(item);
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
