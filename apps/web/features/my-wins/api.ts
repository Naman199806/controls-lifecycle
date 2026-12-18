/** My wins client (brief 264). Offline (no API configured) it runs on ./mock. Personal: the route has no person id. */
import { API_CONFIGURED, api } from "@/lib/api";
import { mockWins } from "./mock";
import type { Wins } from "./types";

export async function getMyWins(week?: string): Promise<Wins> {
  if (!API_CONFIGURED) return mockWins(week);
  return api.get<Wins>("/me/wins", { query: { week } });
}
