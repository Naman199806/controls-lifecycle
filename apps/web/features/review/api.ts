/** Review queue services. Offline (no API configured) they run on an in-memory mock queue. */
import { api, API_CONFIGURED } from "@/lib/api";
import type { ConfirmResult, ReviewItem, ReviewPage } from "@/lib/types";
import type { Corrections, KindFilter } from "./logic";
import { mockReview, seedReview, type MockReviewDb } from "./mock-review";

let db: MockReviewDb | null = null;
const mock = () => (db ??= { items: seedReview() });
const pause = (ms: number) => new Promise((r) => setTimeout(r, ms));
const enc = encodeURIComponent;

/** Pending proposals of one kind (default all), with counts per kind for the filter chips. */
export async function listPending(cursor?: string, kind: KindFilter = "all"): Promise<ReviewPage> {
  if (!API_CONFIGURED) return { items: [...mockReview.pending(mock(), kind)], next_cursor: null, counts: mockReview.counts(mock()) };
  return api.get<ReviewPage>("/review/pending", { query: { limit: 50, cursor, kind } });
}

/** Fired on window after a proposal is confirmed or rejected, so counts elsewhere (the nav badge) can refetch (brief 144). */
export const REVIEW_CHANGED_EVENT = "review:changed";
const changed = <T,>(v: T): T => {
  if (typeof window !== "undefined") window.dispatchEvent(new Event(REVIEW_CHANGED_EVENT));
  return v;
};

/** Confirm through the proposal's own deterministic path. `fix.manufacturer` names a missing manufacturer. */
export async function confirmProposal(id: string, fix: Corrections = {}): Promise<ConfirmResult> {
  const body = fix.manufacturer?.trim() ? { manufacturer: fix.manufacturer.trim() } : undefined;
  if (!API_CONFIGURED) { await pause(300); return changed(mockReview.confirm(mock(), id, body ?? {})); }
  return changed(await api.post<ConfirmResult>(`/review/${enc(id)}/confirm`, body ? { body } : undefined));
}

export async function rejectProposal(id: string, reason: string): Promise<ReviewItem> {
  if (!API_CONFIGURED) { await pause(300); return changed(mockReview.reject(mock(), id, reason)); }
  return changed(await api.post<ReviewItem>(`/review/${enc(id)}/reject`, { body: { reason } }));
}
