/** AI usage services (brief 130). Read-only toward plant systems. Offline (no API configured) they run on ./mock. */
import { api, API_CONFIGURED } from "@/lib/api";
import { mockBudget, mockUsage, setMockBudget } from "./mock";
import type { AiBudget, AiUsage } from "./types";

const pause = (ms: number) => new Promise((r) => setTimeout(r, ms));

export async function getAiUsage(month?: string): Promise<AiUsage> {
  if (!API_CONFIGURED) { await pause(250); return mockUsage(); }
  return api.get<AiUsage>("/ai-usage", { query: month ? { month } : undefined });
}

export async function getAiBudget(): Promise<AiBudget> {
  if (!API_CONFIGURED) { await pause(150); return mockBudget(); }
  return api.get<AiBudget>("/ai-usage/budget");
}

export async function saveAiBudget(monthlyCapUsd: number, alertAtPct: number): Promise<AiBudget> {
  if (!API_CONFIGURED) { await pause(200); return setMockBudget(monthlyCapUsd, alertAtPct); }
  return api.put<AiBudget>("/ai-usage/budget", { body: { monthly_cap_usd: monthlyCapUsd, alert_at_pct: alertAtPct } });
}

export async function clearAiBudget(): Promise<AiBudget> {
  if (!API_CONFIGURED) { await pause(200); return setMockBudget(null); }
  return api.delete<AiBudget>("/ai-usage/budget");
}
