/** Pilot focus services (brief 141). Read-only toward plant systems. Offline (no API configured) they run on ./mock. */
import { api, API_CONFIGURED } from "@/lib/api";
import { mockFocus, mockFocusHome, setMockFocus } from "./mock";
import type { FocusHome, FocusSetting } from "./types";

const pause = (ms = 150) => new Promise((r) => setTimeout(r, ms));

export async function getFocus(): Promise<FocusSetting> {
  if (!API_CONFIGURED) { await pause(50); return mockFocus(); }
  return api.get<FocusSetting>("/focus");
}

/** Owner/admin: turn the short sidebar on or off for the whole company. */
export async function setFocus(enabled: boolean): Promise<FocusSetting> {
  if (!API_CONFIGURED) { await pause(); return setMockFocus(enabled); }
  return api.put<FocusSetting>("/focus", { body: { enabled } });
}

/** Owner/admin: back to the default (on while the company has a pilot). */
export async function resetFocus(): Promise<FocusSetting> {
  if (!API_CONFIGURED) { await pause(); return setMockFocus(null); }
  return api.delete<FocusSetting>("/focus");
}

export async function getFocusHome(lineId: string | null, area?: string): Promise<FocusHome> {
  if (!API_CONFIGURED) { await pause(); return mockFocusHome(lineId ?? "line-a1"); }
  return api.get<FocusHome>("/focus/home", { query: lineId ? { line_id: lineId, ...(area ? { area } : {}) } : undefined });
}
