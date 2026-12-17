/** Alert health, mutes and per-line settings (brief 240). Read-only toward plant systems: these are our own notifications.
 *  Offline (no API configured) they run on the in-memory mock in ./quality-mock. */
import { api, API_CONFIGURED } from "@/lib/api";
import { listLines, listPlants } from "@/features/plants/api";
import * as M from "./quality-mock";
import type { AlertHealth, LineChoice, LineSettings, LineSettingsBody, MuteAudit, MuteIn, MuteRow } from "./quality-types";

const enc = encodeURIComponent;
const pause = (ms = 120) => new Promise((r) => setTimeout(r, ms));

export async function listLineChoices(): Promise<LineChoice[]> {
  if (!API_CONFIGURED) { await pause(); return M.MOCK_LINES; }
  const plants = await listPlants();
  return (await Promise.all(plants.map((p) => listLines(p.id)))).flat().map((l) => ({ id: l.id, name: l.name }));
}

export async function getHealth(opts: { lineId?: string; hours: number }): Promise<AlertHealth> {
  if (!API_CONFIGURED) { await pause(); return M.mockHealth(opts.lineId); }
  return api.get<AlertHealth>("/alerts/health", { query: { line_id: opts.lineId || undefined, hours: opts.hours } });
}

export async function listMutes(lineId?: string): Promise<MuteRow[]> {
  if (!API_CONFIGURED) { await pause(); return M.mockMutes(lineId); }
  return api.get<MuteRow[]>("/alerts/mutes", { query: { line_id: lineId || undefined } });
}

export async function createMute(body: MuteIn): Promise<MuteRow> {
  if (!API_CONFIGURED) { await pause(); return M.mockMute(body); }
  return api.post<MuteRow>("/alerts/mutes", { body });
}

export async function endMute(id: string): Promise<MuteRow> {
  if (!API_CONFIGURED) { await pause(); return M.mockEndMute(id); }
  return api.post<MuteRow>(`/alerts/mutes/${enc(id)}/end`);
}

export async function muteAudit(lineId: string): Promise<MuteAudit[]> {
  if (!API_CONFIGURED) { await pause(); return M.mockAudit(lineId); }
  return api.get<MuteAudit[]>("/alerts/mutes/audit", { query: { line_id: lineId } });
}

export async function getLineSettings(lineId: string): Promise<LineSettings> {
  if (!API_CONFIGURED) { await pause(); return M.mockSettings(lineId); }
  return api.get<LineSettings>(`/alerts/line-settings/${enc(lineId)}`);
}

export async function saveLineSettings(lineId: string, body: LineSettingsBody): Promise<LineSettings> {
  if (!API_CONFIGURED) { await pause(); return M.mockSaveSettings(lineId, body); }
  return api.put<LineSettings>(`/alerts/line-settings/${enc(lineId)}`, { body });
}
