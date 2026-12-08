/** HMI API calls. The lineside view authenticates with its view token only (X-HMI-Token, never a session);
 *  the setup calls use the signed-in engineer's session. Offline (no API configured) both return mock data. */
import { API_CONFIGURED, api, createClient } from "@/lib/api";
import { MOCK_ALARMS, MOCK_REVIEW, MOCK_SETTINGS, MOCK_TOKENS, mockHmiView } from "./mock";
import type {
  AlarmMapPage, AlarmMapUpload, HistoryImport, HmiSettings, HmiToken, HmiTokenCreated, HmiView, MapReview,
} from "./types";

const enc = encodeURIComponent;

/** API base for the HMI view. `NEXT_PUBLIC_HMI_API_URL` (for example "/racklore-api") lets the page call the
 *  API through the same host the HMI loaded it from (collector proxy or plant DMZ, docs/integrations/hmi.md),
 *  so the HMI never needs a route to the internet. Default: the app's API URL. */
export function hmiApiBase(): string | undefined {
  return process.env.NEXT_PUBLIC_HMI_API_URL || undefined;
}

/** A client that sends the view token and nothing else: no session, no tenant, no API key. */
function viewClient(token: string) {
  return createClient({
    baseUrl: hmiApiBase(),
    apiKey: "",
    getAccessToken: async () => null,
    getTenantId: () => null,
    fetch: (input, init) => fetch(input, { ...init, headers: { ...(init?.headers as Record<string, string>), "X-HMI-Token": token } }),
  });
}

export async function getHmiView(machineId: string, token: string): Promise<HmiView> {
  if (!API_CONFIGURED) return mockHmiView(machineId);
  return viewClient(token).get<HmiView>(`/hmi/view/${enc(machineId)}`, { timeoutMs: 4_000 });
}

// ---- setup (engineer) -------------------------------------------------------------------------------

export async function listAlarmMap(machineId: string): Promise<AlarmMapPage> {
  if (!API_CONFIGURED) return { items: MOCK_ALARMS, next_cursor: null };
  return api.get<AlarmMapPage>(`/machines/${enc(machineId)}/hmi/alarm-maps`, { query: { limit: 500 } });
}

export async function getMapReview(machineId: string): Promise<MapReview> {
  if (!API_CONFIGURED) return MOCK_REVIEW;
  return api.get<MapReview>(`/machines/${enc(machineId)}/hmi/alarm-maps/review`);
}

export async function uploadAlarmMap(machineId: string, file: File): Promise<AlarmMapUpload> {
  if (!API_CONFIGURED) return { format: "wincc", created: 5, updated: 0, unchanged: 0, bad_rows: [], review: MOCK_REVIEW };
  const form = new FormData();
  form.append("file", file);
  return api.post<AlarmMapUpload>(`/machines/${enc(machineId)}/hmi/alarm-maps`, { form });
}

export async function confirmAlarmMap(machineId: string, ids?: string[]): Promise<{ confirmed: number; review: MapReview }> {
  if (!API_CONFIGURED) return { confirmed: MOCK_REVIEW.proposed, review: { ...MOCK_REVIEW, proposed: 0, confirmed: MOCK_REVIEW.total } };
  return api.post(`/machines/${enc(machineId)}/hmi/alarm-maps/confirm`, { body: ids ? { ids } : {} });
}

export async function setAlarmFaultCode(machineId: string, rowId: string, faultCode: string) {
  if (!API_CONFIGURED) return MOCK_ALARMS.find((r) => r.id === rowId)!;
  return api.patch(`/machines/${enc(machineId)}/hmi/alarm-maps/${enc(rowId)}`, { body: { fault_code: faultCode } });
}

export async function uploadAlarmHistory(machineId: string, file: File, tz?: string): Promise<HistoryImport> {
  if (!API_CONFIGURED) return { format: "wincc", intervals: 2, imported: 2, still_active: 0, unmapped: [], bad_rows: [], naive_times: false };
  const form = new FormData();
  form.append("file", file);
  if (tz) form.append("tz", tz);
  return api.post<HistoryImport>(`/machines/${enc(machineId)}/hmi/alarm-history`, { form });
}

export async function getHmiSettings(machineId: string): Promise<HmiSettings> {
  if (!API_CONFIGURED) return MOCK_SETTINGS(machineId);
  return api.get<HmiSettings>(`/machines/${enc(machineId)}/hmi/settings`);
}

export async function putHmiSettings(machineId: string, autoOpen: boolean): Promise<HmiSettings> {
  if (!API_CONFIGURED) return { ...MOCK_SETTINGS(machineId), auto_open_incident: autoOpen };
  return api.put<HmiSettings>(`/machines/${enc(machineId)}/hmi/settings`, { body: { auto_open_incident: autoOpen } });
}

export async function listHmiTokens(machineId: string): Promise<HmiToken[]> {
  if (!API_CONFIGURED) return MOCK_TOKENS(machineId);
  return (await api.get<{ items: HmiToken[] }>(`/machines/${enc(machineId)}/hmi/tokens`)).items;
}

export async function createHmiToken(machineId: string, label: string): Promise<HmiTokenCreated> {
  if (!API_CONFIGURED) {
    const token = "hmi_MockTokenShownOnceOnly_123456";
    return { ...MOCK_TOKENS(machineId)[0], label, token, view_path: `/hmi/${machineId}?t=${token}` };
  }
  return api.post<HmiTokenCreated>(`/machines/${enc(machineId)}/hmi/tokens`, { body: { label: label || null } });
}

export async function revokeHmiToken(machineId: string, tokenId: string): Promise<HmiToken> {
  if (!API_CONFIGURED) return { ...MOCK_TOKENS(machineId)[0], id: tokenId, revoked_at: new Date().toISOString() };
  return api.post<HmiToken>(`/machines/${enc(machineId)}/hmi/tokens/${enc(tokenId)}/revoke`);
}

/** The printable QR sticker (PDF). It makes a token labelled "QR sticker", revocable like any other. */
export async function downloadSticker(machineId: string, webBaseUrl: string): Promise<boolean> {
  if (!API_CONFIGURED) return false;
  let blob: Blob | null = null;
  // The shared client parses JSON; hand it a stub body on success and keep the PDF bytes here.
  const client = createClient({
    fetch: async (input, init) => {
      const res = await fetch(input, init);
      if (!res.ok) return res;
      blob = await res.blob();
      return new Response("{}", { status: 200, headers: { "Content-Type": "application/json" } });
    },
  });
  await client.post(`/machines/${enc(machineId)}/hmi/sticker.pdf`, { body: { web_base_url: webBaseUrl } });
  if (!blob) return false;
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `hmi-sticker-${machineId}.pdf`;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 10_000);
  return true;
}
