/** Weekly line review client (brief 212). Read-only. Offline (no API configured) it runs on the sample in ./mock. */
import { API_CONFIGURED, api } from "@/lib/api";
import { sampleReview } from "./mock";
import type { Review } from "./types";

export async function getReview(lineId: string, week?: string | null): Promise<Review> {
  if (!API_CONFIGURED) { await new Promise((r) => setTimeout(r, 120)); return sampleReview(lineId, week); }
  const q = week ? `?week=${encodeURIComponent(week)}` : "";
  return api.get<Review>(`/lines/${encodeURIComponent(lineId)}/weekly-review${q}`);
}
