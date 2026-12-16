/** My lines client (brief 233). Read-only toward plant systems; offline it runs on ./mock. */
import { API_CONFIGURED, api } from "../../lib/api";
import * as M from "./mock";
import type { MyLine, MyLines } from "./types";

export { API_CONFIGURED as MY_LINES_USES_API };
const pause = () => new Promise((r) => setTimeout(r, 120));

export async function getMyLines(): Promise<MyLines> {
  if (!API_CONFIGURED) { await pause(); return M.mockLines(); }
  return api.get<MyLines>("/my-lines");
}
export async function getMyLine(id: string): Promise<MyLine> {
  if (!API_CONFIGURED) { await pause(); return M.mockLine(id); }
  return api.get<MyLine>(`/my-lines/${encodeURIComponent(id)}`);
}
export async function setWeeklySummary(enabled: boolean): Promise<boolean> {
  if (!API_CONFIGURED) { await pause(); return M.mockWeekly(enabled); }
  return (await api.put<{ enabled: boolean }>("/my-lines/weekly-summary", { body: { enabled } })).enabled;
}
