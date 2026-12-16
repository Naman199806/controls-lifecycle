/** Me overview client (brief 232). Offline (no API configured) it runs on ./mock. Read-only. */
import { API_CONFIGURED, api } from "@/lib/api";
import type { components } from "@/lib/api/schema";
import { mockSummary } from "./mock";

export type Summary = components["schemas"]["MeSummary"];
export { API_CONFIGURED as ME_USES_API };

export async function getSummary(): Promise<Summary> {
  if (!API_CONFIGURED) return mockSummary();
  return api.get<Summary>("/me/summary");
}
