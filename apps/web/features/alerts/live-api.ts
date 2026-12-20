/** Live alerts (brief 290). Offline (no API configured) they run on the sample in ./live-mock. */
import { api, API_CONFIGURED } from "@/lib/api";
import * as M from "./live-mock";
import type { LiveAlertAction, LiveAlerts, LiveWeekly } from "./live-types";

const enc = encodeURIComponent;
const pause = (ms = 100) => new Promise((r) => setTimeout(r, ms));

export async function getLiveAlerts(lineId: string): Promise<LiveAlerts> {
  if (!API_CONFIGURED) { await pause(); return M.mockLiveAlerts(lineId); }
  return api.get<LiveAlerts>(`/lines/${enc(lineId)}/live-alerts`);
}

export async function actOnLiveAlert(lineId: string, alertId: string, action: LiveAlertAction, snoozeHours?: number): Promise<void> {
  if (!API_CONFIGURED) { await pause(); M.mockAct(action, snoozeHours); return; }
  await api.post(`/lines/${enc(lineId)}/live-alerts/act`, { body: { alert_id: alertId, action, snooze_hours: snoozeHours } });
}

export async function getLiveWeekly(): Promise<LiveWeekly> {
  if (!API_CONFIGURED) { await pause(); return M.mockWeekly(); }
  return api.get<LiveWeekly>("/me/live-alerts/weekly");
}

/** Sample mode only: the sample Filler starts again, so the sample alert resolves. Does nothing against a real API. */
export function restartSampleFiller(): void {
  if (!API_CONFIGURED) M.restartSampleFiller();
}
