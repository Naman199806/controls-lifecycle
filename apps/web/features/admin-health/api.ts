/** Admin › Health calls (brief 279). Platform admins only (scope `admin`). Offline they run on ./mock. */
import { API_CONFIGURED, api } from "@/lib/api";
import { MOCK_HEALTH } from "./mock";
import type { AdminHealth } from "./types";

export async function getAdminHealth(): Promise<AdminHealth> {
  if (!API_CONFIGURED) { await new Promise((r) => setTimeout(r, 150)); return MOCK_HEALTH(); }
  return api.get<AdminHealth>("/admin/health");
}
