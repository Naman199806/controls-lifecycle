/** Review queue services. Offline (no API configured) they run on an in-memory mock queue. */
import { api, API_CONFIGURED } from "@/lib/api";
import type { ConfirmResult, ReviewItem, ReviewPage } from "@/lib/types";
import { mockReview, seedReview, type MockReviewDb } from "./mock-review";

let db: MockReviewDb | null = null;
const mock = () => (db ??= { items: seedReview() });
const pause = (ms: number) => new Promise((r) => setTimeout(r, ms));
const enc = encodeURIComponent;

export async function listPending(cursor?: string): Promise<ReviewPage> {
  if (!API_CONFIGURED) return { items: [...mockReview.pending(mock())], next_cursor: null };
  return api.get<ReviewPage>("/review/pending", { query: { limit: 50, cursor } });
}

export async function confirmProposal(id: string): Promise<ConfirmResult> {
  if (!API_CONFIGURED) { await pause(300); return mockReview.confirm(mock(), id); }
  return api.post<ConfirmResult>(`/review/${enc(id)}/confirm`);
}

export async function rejectProposal(id: string, reason: string): Promise<ReviewItem> {
  if (!API_CONFIGURED) { await pause(300); return mockReview.reject(mock(), id, reason); }
  return api.post<ReviewItem>(`/review/${enc(id)}/reject`, { body: { reason } });
}
