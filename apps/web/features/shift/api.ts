/** Shift handover and meeting services (brief 93). The API decides (fixed rules, sign-off rules); the web shows
 *  and sends. Offline (no API configured) the same calls run against ./mock. Read-only toward the plant: nothing
 *  here writes to a PLC, MES or CMMS, and nothing is emailed (the summary text is for copying). */
import { api, API_CONFIGURED } from "@/lib/api";
import * as mock from "./mock";
import type {
  MeetingAction, MeetingBoard, NewMeetingAction, ReportEdit, ShiftOverview, ShiftReport,
} from "./types";

const enc = encodeURIComponent;
const pause = (ms: number) => new Promise((r) => setTimeout(r, ms));

export async function getShiftOverview(lineId: string, lineName: string): Promise<ShiftOverview> {
  if (!API_CONFIGURED) { await pause(120); return mock.mockOverview(lineId, lineName); }
  return api.get<ShiftOverview>(`/lines/${enc(lineId)}/shift`);
}

export async function getShiftReport(id: string): Promise<ShiftReport> {
  if (!API_CONFIGURED) { await pause(120); return { ...mock.mockReportById(id) }; }
  return api.get<ShiftReport>(`/shift-reports/${enc(id)}`);
}

export async function buildShiftReport(lineId: string, shift: "last" | "current" = "last"): Promise<ShiftReport> {
  if (!API_CONFIGURED) { await pause(300); return { ...mock.mockReport() }; }
  return api.post<ShiftReport>(`/lines/${enc(lineId)}/shift-reports`, { body: { shift }, timeoutMs: 60_000 });
}

export async function rebuildShiftReport(id: string): Promise<ShiftReport> {
  if (!API_CONFIGURED) { await pause(300); return { ...mock.mockReport() }; }
  return api.post<ShiftReport>(`/shift-reports/${enc(id)}/rebuild`, { timeoutMs: 60_000 });
}

export async function editShiftReport(id: string, body: ReportEdit): Promise<ShiftReport> {
  if (!API_CONFIGURED) { await pause(150); return mock.mockEdit(body); }
  return api.patch<ShiftReport>(`/shift-reports/${enc(id)}`, { body });
}

export async function signShiftReport(id: string, name: string): Promise<ShiftReport> {
  if (!API_CONFIGURED) { await pause(150); return mock.mockSign(name); }
  return api.post<ShiftReport>(`/shift-reports/${enc(id)}/sign`, { body: { name } });
}

export async function acknowledgeShiftReport(id: string, name: string): Promise<ShiftReport> {
  if (!API_CONFIGURED) { await pause(150); return mock.mockAcknowledge(name); }
  return api.post<ShiftReport>(`/shift-reports/${enc(id)}/acknowledge`, { body: { name } });
}

export async function getMeetingBoard(lineId: string, lineName: string): Promise<MeetingBoard> {
  if (!API_CONFIGURED) { await pause(120); return mock.mockBoard(lineId, lineName); }
  return api.get<MeetingBoard>(`/lines/${enc(lineId)}/meeting`);
}

export async function addMeetingAction(lineId: string, body: NewMeetingAction): Promise<MeetingAction> {
  if (!API_CONFIGURED) { await pause(150); return mock.mockAddAction(body); }
  return api.post<MeetingAction>(`/lines/${enc(lineId)}/meeting-actions`, { body });
}

export async function updateMeetingAction(id: string, patch: Partial<Pick<MeetingAction,
  "title" | "category" | "owner_name" | "due_on" | "status">>): Promise<MeetingAction> {
  if (!API_CONFIGURED) { await pause(120); return mock.mockUpdateAction(id, patch); }
  return api.patch<MeetingAction>(`/meeting-actions/${enc(id)}`, { body: patch });
}
