/** Papercuts client (brief 264). Offline (no API configured) it runs on ./mock. Read-only toward plant systems. */
import { API_CONFIGURED, api, createClient } from "@/lib/api";
import * as M from "./mock";
import type { Papercut, PapercutIn, PapercutList, PapercutPatch, Status } from "./types";

export { API_CONFIGURED as PAPERCUTS_USE_API };
const pause = () => new Promise((r) => setTimeout(r, 60));
export const PAPERCUTS_CHANGED = "papercuts:changed";
const fire = () => { if (typeof window !== "undefined") window.dispatchEvent(new Event(PAPERCUTS_CHANGED)); };

export async function flagPapercut(p: PapercutIn): Promise<Papercut> {
  const row = API_CONFIGURED ? await api.post<Papercut>("/papercuts", { body: p }) : (await pause(), M.mockFlag(p));
  if (!API_CONFIGURED) rememberShot(row.id, p.screenshot);
  fire();
  return row;
}
export async function myPapercuts(): Promise<PapercutList> {
  if (!API_CONFIGURED) { await pause(); return M.mockMine(); }
  return api.get<PapercutList>("/me/papercuts");
}
export async function markRepliesSeen(): Promise<void> {
  if (!API_CONFIGURED) { M.mockSeen(); fire(); return; }
  await api.post("/me/papercuts/seen");
  fire();
}
export async function allPapercuts(status?: Status, cursor?: string): Promise<PapercutList> {
  if (!API_CONFIGURED) { await pause(); return M.mockAll(status); }
  return api.get<PapercutList>("/papercuts", { query: { status, cursor } });
}
export async function answerPapercut(id: string, patch: PapercutPatch): Promise<Papercut> {
  const row = API_CONFIGURED ? await api.patch<Papercut>(`/papercuts/${encodeURIComponent(id)}`, { body: patch }) : (await pause(), M.mockAnswer(id, patch));
  fire();
  return row;
}
/** The path the browser can load the image from (cookies/headers are sent by the shared client only for fetches, so it is fetched as a blob). */
export const screenshotPath = (id: string) => `/papercuts/${encodeURIComponent(id)}/screenshot`;

const shots = new Map<string, string>();
/** Offline only: the mock keeps the picture in memory (it is too big for session storage). */
export const rememberShot = (id: string, url: string | null | undefined) => { if (url) shots.set(id, url); };

/** The screenshot as a URL an <img> can show (an object URL made from an authenticated fetch), or null. */
export async function loadScreenshot(id: string): Promise<string | null> {
  if (!API_CONFIGURED) return shots.get(id) ?? null;
  let blob: Blob | null = null;
  const client = createClient({
    fetch: async (input, init) => {
      const res = await fetch(input, init);
      if (!res.ok) return res;
      blob = await res.blob();
      return new Response("{}", { status: 200, headers: { "Content-Type": "application/json" } });
    },
  });
  try { await client.get(screenshotPath(id)); } catch { return null; }
  return blob ? URL.createObjectURL(blob) : null;
}
