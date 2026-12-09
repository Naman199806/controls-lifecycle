/** Embed and chat API calls (brief 117). The panels authenticate with their embed token only (X-Embed-Token, never a
 *  session) and say which site frames them (X-Embed-Parent). Setup calls use the signed-in engineer's session.
 *  Offline (no API configured) everything returns sample data. */
import { API_CONFIGURED, api, createClient } from "@/lib/api";
import { MOCK_INSTALLS, MOCK_LOG, MOCK_TOKENS, mockLine, mockMachine } from "./mock";
import type {
  ChatInstall, ChatLogEntry, EmbedLine, EmbedMachine, EmbedToken, EmbedTokenCreated,
} from "./types";

const enc = encodeURIComponent;

export const isMockMode = () => !API_CONFIGURED;

/** A client that sends the embed token and nothing else: no session, no tenant, no API key. */
function panelClient(token: string, parent: string | null) {
  return createClient({
    apiKey: "",
    getAccessToken: async () => null,
    getTenantId: () => null,
    fetch: (input, init) => fetch(input, {
      ...init,
      credentials: "omit",
      headers: { ...(init?.headers as Record<string, string>), "X-Embed-Token": token, ...(parent ? { "X-Embed-Parent": parent } : {}) },
    }),
  });
}

export async function getEmbedMachine(machineId: string, token: string, parent: string | null): Promise<EmbedMachine> {
  if (!API_CONFIGURED) return mockMachine(machineId);
  return panelClient(token, parent).get<EmbedMachine>(`/embed/machine/${enc(machineId)}`, { timeoutMs: 8_000 });
}

export async function getEmbedLine(lineId: string, token: string, parent: string | null): Promise<EmbedLine> {
  if (!API_CONFIGURED) return mockLine(lineId);
  return panelClient(token, parent).get<EmbedLine>(`/embed/line/${enc(lineId)}`, { timeoutMs: 8_000 });
}

/** A floor label scanned on a CMMS tablet -> the machine its line token covers. */
export async function scanLabel(floorTag: string, token: string): Promise<{ machine_id: string; machine_name: string }> {
  if (!API_CONFIGURED) return { machine_id: "m4", machine_name: "Robot 4" };
  return panelClient(token, null).get(`/embed/scan/${enc(floorTag)}`, { timeoutMs: 8_000 });
}

// ---- setup (engineer) ---------------------------------------------------------------------------

export async function listEmbedTokens(q: { machine_id?: string; line_id?: string }): Promise<EmbedToken[]> {
  if (!API_CONFIGURED) return MOCK_TOKENS;
  return (await api.get<{ items: EmbedToken[] }>("/embed/tokens", { query: q })).items;
}

export async function createEmbedToken(body: { scope: "machine" | "line"; target_id: string; allowed_origins: string[]; label: string | null; expires_in_days: number }): Promise<EmbedTokenCreated> {
  if (!API_CONFIGURED) {
    const token = "emb_SampleTokenShownOnceOnly_0123456789abcd";
    return { ...MOCK_TOKENS[0], scope: body.scope, label: body.label, allowed_origins: body.allowed_origins, token,
      embed_url: `/embed/${body.scope}/${body.target_id}?t=${token}`, embed_path: `/embed/${body.scope}/${body.target_id}` };
  }
  return api.post<EmbedTokenCreated>("/embed/tokens", { body });
}

export async function revokeEmbedToken(id: string): Promise<EmbedToken> {
  if (!API_CONFIGURED) return { ...MOCK_TOKENS[0], id, revoked: true, revoked_at: new Date().toISOString() };
  return api.post<EmbedToken>(`/embed/tokens/${enc(id)}/revoke`);
}

export async function listChatInstalls(): Promise<ChatInstall[]> {
  if (!API_CONFIGURED) return MOCK_INSTALLS;
  return (await api.get<{ items: ChatInstall[] }>("/chat/installs")).items;
}

export async function createChatInstall(body: { platform: "teams" | "slack"; workspace_id: string; workspace_name: string | null }): Promise<ChatInstall> {
  if (!API_CONFIGURED) return { ...MOCK_INSTALLS[0], ...body, id: `ci-${Date.now()}`, channels: [] };
  return api.post<ChatInstall>("/chat/installs", { body });
}

export async function mapChatChannel(installId: string, body: { channel_id: string; line_id: string; name: string | null }): Promise<ChatInstall> {
  if (!API_CONFIGURED) return { ...MOCK_INSTALLS[0], channels: [...MOCK_INSTALLS[0].channels, body] };
  return api.post<ChatInstall>(`/chat/installs/${enc(installId)}/channels`, { body });
}

export async function unmapChatChannel(installId: string, channelId: string): Promise<ChatInstall> {
  if (!API_CONFIGURED) return { ...MOCK_INSTALLS[0], channels: MOCK_INSTALLS[0].channels.filter((c) => c.channel_id !== channelId) };
  return api.delete<ChatInstall>(`/chat/installs/${enc(installId)}/channels`, { query: { channel_id: channelId } });
}

export async function setChatInstallStatus(installId: string, status: "active" | "disabled"): Promise<ChatInstall> {
  if (!API_CONFIGURED) return { ...MOCK_INSTALLS[0], status };
  return api.post<ChatInstall>(`/chat/installs/${enc(installId)}/status`, { body: { status } });
}

export async function listChatLog(): Promise<ChatLogEntry[]> {
  if (!API_CONFIGURED) return MOCK_LOG;
  return (await api.get<{ items: ChatLogEntry[] }>("/chat/log", { query: { limit: 50 } })).items;
}
