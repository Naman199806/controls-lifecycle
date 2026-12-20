/** Ops status calls (brief 291). `/admin/ops` is for Racklore staff (scope `admin`); the tenant status is public. Offline they run on ./mock. */
import { API_CONFIGURED, api } from "@/lib/api";
import { MOCK_OPS, MOCK_PUBLIC } from "./mock";
import type { OpsStatus, PublicStatus } from "./types";

export async function getOpsStatus(): Promise<OpsStatus> {
  if (!API_CONFIGURED) { await new Promise((r) => setTimeout(r, 150)); return MOCK_OPS(); }
  return api.get<OpsStatus>("/admin/ops");
}

export async function getPublicStatus(tenantId: string): Promise<PublicStatus> {
  if (!API_CONFIGURED) { await new Promise((r) => setTimeout(r, 100)); return MOCK_PUBLIC(tenantId); }
  return api.get<PublicStatus>(`/public/status/${encodeURIComponent(tenantId)}`);
}
