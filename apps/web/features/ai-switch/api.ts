/** The company "AI off" switch (brief 321). With no API configured it keeps sample state in the browser tab. */
import { API_CONFIGURED, api } from "@/lib/api";
import type { components } from "@/lib/api/schema";

export type AiSetting = components["schemas"]["AiSettingOut"];

/** Fired after a change so the banner updates without a reload. */
export const AI_CHANGED = "ai-switch-changed";

let sample: AiSetting = { ai_off: false, updated_by: null, updated_at: null };

/** Sample mode: a company made in guided setup starts with AI off, as on the server. */
export function startSampleCompany(): void {
  if (API_CONFIGURED) return;
  sample = { ai_off: true, updated_by: null, updated_at: null };
  window.dispatchEvent(new Event(AI_CHANGED));
}

export async function getAiSetting(): Promise<AiSetting> {
  if (!API_CONFIGURED) return { ...sample };
  return api.get<AiSetting>("/settings/ai");
}

export async function putAiSetting(aiOff: boolean): Promise<AiSetting> {
  let out: AiSetting;
  if (!API_CONFIGURED) out = sample = { ai_off: aiOff, updated_by: null, updated_at: new Date().toISOString() };
  else out = await api.put<AiSetting>("/settings/ai", { body: { ai_off: aiOff } });
  window.dispatchEvent(new Event(AI_CHANGED));
  return out;
}
