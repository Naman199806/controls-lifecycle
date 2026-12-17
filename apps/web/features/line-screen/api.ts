/** Line-side screen data (brief 251). One GET with the screen token and nothing else: no session, no tenant, no key.
 *  There is no write call in this file and none may be added. The token is an embed line token an admin creates under
 *  /embed/setup; the server refuses it for anything but reading. Without an API configured the screen shows sample data. */
import { API_CONFIGURED, createClient } from "@/lib/api";
import type { ScreenData, ScreenLine, ShiftFigures } from "./logic";
import { sampleScreen } from "./sample";

export const isSampleMode = () => !API_CONFIGURED;

function readOnlyClient(token: string) {
  return createClient({
    apiKey: "", getAccessToken: async () => null, getTenantId: () => null,
    fetch: (input, init) => fetch(input, { ...init, method: "GET", credentials: "omit", headers: { ...(init?.headers as Record<string, string>), "X-Embed-Token": token } }),
  });
}

export async function getScreen(lineId: string, token: string, now: Date = new Date()): Promise<ScreenData> {
  if (!API_CONFIGURED) return sampleScreen(lineId, now);
  const line = await readOnlyClient(token).get<ScreenLine & { view_only?: boolean }>(`/embed/line/${encodeURIComponent(lineId)}`, { timeoutMs: 8_000 });
  // Output against plan and the next changeover are not served to a screen token yet (see the PR's open questions).
  const shift: ShiftFigures | null = null;
  return { line, shift, sample: false };
}
