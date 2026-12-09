/** The CSP for an embed page (brief 117), for `proxy.ts` to set on the response (integration note):
 *
 *    if (isEmbedPanelPath(pathname)) response.headers.set("Content-Security-Policy",
 *      await embedFramePolicy(request.nextUrl.search, process.env.NEXT_PUBLIC_INGEST_URL));
 *
 *  It asks the API which sites this token may be framed by (GET /embed/frame-policy). Unknown or revoked token,
 *  API down: only Racklore itself may frame the page. Pure apart from the injected fetch. */
import { tokenFrom } from "./logic";

export const SELF_ONLY = "frame-ancestors 'self'";
const VALUE = /^'self'( https?:\/\/[a-z0-9.-]+(:\d{1,5})?)*$/;

export function isEmbedPanelPath(pathname: string): boolean {
  return /^\/embed\/(machine|line)\/[^/]+\/?$/.test(pathname);
}

export async function embedFramePolicy(search: string, apiBase: string | undefined,
  fetchImpl: typeof fetch = fetch, timeoutMs = 1500): Promise<string> {
  const token = tokenFrom(search);
  if (!token || !apiBase) return SELF_ONLY;
  try {
    const res = await fetchImpl(`${apiBase.replace(/\/+$/, "")}/embed/frame-policy`, {
      headers: { "X-Embed-Token": token }, cache: "no-store", signal: AbortSignal.timeout(timeoutMs),
    });
    if (!res.ok) return SELF_ONLY;
    const v = (await res.json() as { frame_ancestors?: unknown }).frame_ancestors;
    return typeof v === "string" && VALUE.test(v) ? `frame-ancestors ${v}` : SELF_ONLY;
  } catch {
    return SELF_ONLY;
  }
}
