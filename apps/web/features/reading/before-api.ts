/** Past imports and the read-only comparison (brief 394). Without an API: synthetic sample rows. */
import { api, API_CONFIGURED } from "@/lib/api";

export interface PastImport { id: string; kind: "work_orders" | "mes" | "process"; filename: string; created_at: string }
export interface Recheck { compared: number; differing: number; differences: { row: number; field: string; stored: string; new: string }[] }
export interface PastPage { items: PastImport[]; next_cursor?: string | null }

const SAMPLE: PastImport[] = [{ id: "sample-wo", kind: "work_orders", filename: "sample-work-orders.csv", created_at: "2026-11-09T08:00:00Z" }];

export async function listPast(cursor?: string | null): Promise<PastPage> {
  if (!API_CONFIGURED) return { items: SAMPLE, next_cursor: null };
  return api.get<PastPage>("/imports/recheck", { query: { limit: 20, cursor: cursor ?? undefined } });
}

export async function recheck(imp: PastImport, file: File): Promise<Recheck> {
  if (!API_CONFIGURED) return { compared: 6, differing: 1, differences: [{ row: 3, field: "downtime_minutes", stored: "1250", new: "1" }] };
  const form = new FormData();
  form.append("file", file);
  return api.post<Recheck>(`/imports/recheck/${imp.kind}/${encodeURIComponent(imp.id)}`, { form });
}
